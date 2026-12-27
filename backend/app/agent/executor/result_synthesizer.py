from typing import Any


def synthesize_result(message: str, tool_results: list[dict[str, Any]]) -> str:
    successful = [result for result in tool_results if result.get("success")]
    if not successful:
        return "任务未产生可用结果。"
    # Preserve a successful controlled answer from chat.answer when a later
    # optional synthesis step is absent or unavailable.  Falling back to the
    # user's raw request makes the UI look successful while answering nothing.
    for result in reversed(successful):
        answer = result.get("data", {}).get("answer")
        if isinstance(answer, str) and answer.strip():
            return answer.strip()
    if any(result.get("data", {}).get("layer") for result in successful):
        return "已完成数据查询，并生成了可加入地图的 AI 结果图层。"
    if any(result.get("data", {}).get("workflow_id") for result in successful):
        return "已完成受控工作流处理。"
    if any(result.get("data", {}).get("citations") for result in successful):
        return "已完成知识库检索，并整理了相关依据。"
    return f"已完成任务：{message}"
