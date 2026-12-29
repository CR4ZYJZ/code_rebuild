"""An illustrative project. The analyzer never runs it."""
from access import check_permission
from actions import approve_ticket, reject_ticket, record_review, notify


def review_ticket(ticket, reviewer, decision):
    """工单审核流程"""
    if check_permission(reviewer, ticket):
        if decision == "approve":
            approve_ticket(ticket)
        else:
            reject_ticket(ticket)
        record_review(ticket, reviewer)
        notify(ticket)
    else:
        raise PermissionError("无审核权限")
    return ticket["status"]
