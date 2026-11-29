
def _proposal_line(message: dict) -> str:
    proposal = message.get("proposal")
    if not isinstance(proposal, dict):
        return ""
    checks = proposal.get("checks")
    return ("구현 신청: plan=" + str(proposal.get("plan", ""))
            + "; checks=" + (", ".join(map(str, checks)) if isinstance(checks, list) else str(checks or "")))
