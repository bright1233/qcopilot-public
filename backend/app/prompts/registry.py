from pathlib import Path


class PromptRegistry:
    def __init__(self, root: Path | None = None) -> None:
        self.root = root or Path(__file__).parent / "versions"

    def get(self, name: str, version: str = "v1") -> str:
        path = self.root / version / f"{name}.md"
        if not path.is_file():
            raise FileNotFoundError(f"Prompt not found: {name}@{version}")
        return path.read_text(encoding="utf-8")


prompt_registry = PromptRegistry()
