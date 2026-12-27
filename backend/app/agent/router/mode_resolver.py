from app.agent.router.route_schema import CopilotMode, ResolvedMode


class ModeResolver:
    """Resolve the user's explicit mode before any automatic classification."""

    def resolve(self, requested_mode: CopilotMode) -> ResolvedMode:
        return ResolvedMode(
            requested_mode=requested_mode,
            effective_mode=requested_mode,
            is_auto=requested_mode == "auto",
        )
