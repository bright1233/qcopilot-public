"""Static audit for QCopilot Vue controls.

The audit is deliberately dependency-free so it can run before the frontend is
installed and in CI. It counts source control definitions, not repeated runtime
instances created by v-for. The report distinguishes controls with no action
from editable controls whose value is not bound to state.
"""

from __future__ import annotations

import argparse
import json
import re
from dataclasses import asdict, dataclass
from pathlib import Path


CONTROL_PATTERN = re.compile(
    r"<(?P<tag>a-button|button|a-switch|a-pagination|a-upload|"
    r"a-input(?:-[\w-]+)?|a-select|a-checkbox(?:-[\w-]+)?|"
    r"a-textarea|a-radio(?:-[\w-]+)?|a|RouterLink)(?=\s|/?>)",
    re.IGNORECASE,
)
TEMPLATE_TOKEN = re.compile(r"<template\b[^>]*>|</template>", re.IGNORECASE)
EVENT_PATTERN = re.compile(
    r"@(click|change|ok|cancel|finish|submit|confirm|update(?::|\.)[^=\s]+|"
    r"input|search|select|blur|focus|keydown|press-enter|"
    r"dropdown-visible-change|open-change)(?:\.[\w-]+)*\s*=",
    re.IGNORECASE,
)
MODEL_PATTERN = re.compile(
    r"v-model(?:[:.][\w-]+)?\s*=|@(?:update|change)(?:(?::|\.)[\w-]+)?(?:\.[\w-]+)*\s*=",
    re.IGNORECASE,
)
NAV_PATTERN = re.compile(r"(?::?href|:to|\bto)\s*=", re.IGNORECASE)
STATIC_DISABLED_PATTERN = re.compile(
    r"(?<![:\w-])disabled(?:\s|=|$)", re.IGNORECASE
)
STATIC_VALUE_PATTERN = re.compile(
    r"(?<![:\w-])(?:value|default-value)\s*=|:value\s*=",
    re.IGNORECASE,
)
STATIC_CHECKED_PATTERN = re.compile(
    r"(?<![:\w-])checked(?:\s|/?>|=|$)|:checked\s*=",
    re.IGNORECASE,
)
FORM_TAGS = {"a-input", "a-input-password", "a-select", "a-checkbox", "a-textarea", "a-radio", "a-switch"}
ACTION_TAGS = {"a-button", "button", "a-switch", "a-pagination", "a"}


@dataclass(frozen=True)
class ControlFinding:
    file: str
    tag: str
    line: int
    category: str
    attributes: str


def outer_template(source: str) -> tuple[str, int]:
    """Return the outer template body and its source offset."""

    depth = 0
    start = None
    for token in TEMPLATE_TOKEN.finditer(source):
        if token.group(0).lower().startswith("</"):
            depth -= 1
            if depth == 0 and start is not None:
                return source[start : token.start()], start
        else:
            if depth == 0:
                start = token.end()
            depth += 1
    return "", 0


def opening_tag_attributes(template: str, match: re.Match[str]) -> tuple[str, int]:
    """Read attributes until the tag's closing >, respecting quotes and braces."""

    index = match.end()
    quote: str | None = None
    brace_depth = 0
    while index < len(template):
        char = template[index]
        if quote:
            if char == quote and template[index - 1] != "\\":
                quote = None
        elif char in "'\"`":
            quote = char
        elif char == "{":
            brace_depth += 1
        elif char == "}" and brace_depth:
            brace_depth -= 1
        elif char == ">" and brace_depth == 0:
            return template[match.end() : index], index
        index += 1
    return template[match.end() :], len(template)


def has_parent(template: str, position: int, tag: str) -> bool:
    """Best-effort parent check for the wrapper components relevant to actions."""

    opening = re.compile(rf"<{tag}(?:\s|>)", re.IGNORECASE)
    closing = re.compile(rf"</{tag}\s*>", re.IGNORECASE)
    return len(opening.findall(template[:position])) > len(closing.findall(template[:position]))


def audit_file(path: Path, root: Path) -> list[ControlFinding]:
    source = path.read_text(encoding="utf-8", errors="replace")
    template, offset = outer_template(source)
    findings: list[ControlFinding] = []
    for match in CONTROL_PATTERN.finditer(template):
        tag = match.group("tag").lower()
        attributes, _ = opening_tag_attributes(template, match)
        line = source.count("\n", 0, offset + match.start()) + 1
        compact_attrs = " ".join(attributes.strip().split())
        hidden = bool(re.search(r"v-if\s*=\s*['\"]false['\"]", attributes, re.IGNORECASE))
        disabled = bool(STATIC_DISABLED_PATTERN.search(attributes))
        has_event = bool(EVENT_PATTERN.search(attributes))
        has_navigation = bool(NAV_PATTERN.search(attributes))
        parent_navigation = has_parent(template, match.start(), "RouterLink")
        parent_form_submit = has_parent(template, match.start(), "a-form") and bool(
            re.search(r"@submit(?:\.[\w-]+)*\s*=", template[: match.start()], re.IGNORECASE)
        )
        parent_dropdown = has_parent(template, match.start(), "a-dropdown")
        parent_popover = has_parent(template, match.start(), "a-popover")
        # Ant Design uses the trigger element as a plain child: the action is
        # delegated to the wrapping component rather than expressed as a Vue
        # event on the native button.
        delegated_component_trigger = tag == "button" and (parent_dropdown or parent_popover)
        native_submit = tag == "a-button" and re.search(r"html-type\s*=\s*['\"]submit", attributes, re.IGNORECASE) and parent_form_submit
        is_form_control = tag in FORM_TAGS or tag.startswith("a-input")
        has_static_value = bool(STATIC_VALUE_PATTERN.search(attributes) or STATIC_CHECKED_PATTERN.search(attributes))
        unbound = is_form_control and not MODEL_PATTERN.search(attributes) and (
            tag == "a-switch" or has_static_value
        )

        if tag in ACTION_TAGS and not hidden and not disabled and not unbound and not has_event and not has_navigation:
            if not parent_navigation and not delegated_component_trigger and not native_submit:
                findings.append(ControlFinding(str(path.relative_to(root)), tag, line, "no_action", compact_attrs))

        if unbound:
            findings.append(ControlFinding(str(path.relative_to(root)), tag, line, "unbound", compact_attrs))

        if disabled:
            findings.append(ControlFinding(str(path.relative_to(root)), tag, line, "disabled", compact_attrs))
    return findings


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("src"), help="Vue source root")
    parser.add_argument("--json", action="store_true", help="Emit machine-readable JSON")
    args = parser.parse_args()

    root = args.root.resolve()
    if not root.exists():
        raise SystemExit(f"Vue source root does not exist: {root}")

    files = sorted(root.rglob("*.vue"))
    findings = [finding for path in files for finding in audit_file(path, root)]
    counts = {
        "vue_files": len(files),
        "no_action": sum(item.category == "no_action" for item in findings),
        "unbound": sum(item.category == "unbound" for item in findings),
        "disabled": sum(item.category == "disabled" for item in findings),
    }
    by_file: dict[str, dict[str, int]] = {}
    for item in findings:
        by_file.setdefault(item.file, {}).setdefault(item.category, 0)
        by_file[item.file][item.category] += 1

    payload = {"counts": counts, "by_file": by_file, "findings": [asdict(item) for item in findings]}
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0

    print(f"Vue files scanned: {counts['vue_files']}")
    print(f"No-action controls: {counts['no_action']}")
    print(f"Unbound editable controls: {counts['unbound']}")
    print(f"Static disabled controls: {counts['disabled']}")
    print("\nBy file:")
    for file, file_counts in sorted(by_file.items()):
        details = ", ".join(f"{key}={value}" for key, value in sorted(file_counts.items()))
        print(f"- {file}: {details}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
