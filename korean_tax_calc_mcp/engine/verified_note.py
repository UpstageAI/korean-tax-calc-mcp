"""법령 확인 기준일 뒤의 날짜에 붙이는 안내 — 도구마다 같은 문구를 쓰게 한곳에 둔다."""
from datetime import date


def after_verified_note(verified: date, known: str | None = None) -> str:
    """verified = 조문 원문을 대조한 날. known = 그 뒤에 대해 이 도구가 확인해 둔 사실(조회일·범위와 함께 적는다)."""
    note = f"확인 기준일({verified.isoformat()}) 이후 — 개정 여부 미확인"
    if known:
        note += f"({known})"
    return note + ". 그 날짜에 시행되는 조문은 조문 MCP(korean-tax-mcp)에서 확인"
