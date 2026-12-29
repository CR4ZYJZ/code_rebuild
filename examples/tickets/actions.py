def approve_ticket(ticket):
    """通过工单"""
    set_status(ticket, "approved")


def reject_ticket(ticket):
    """驳回工单"""
    set_status(ticket, "rejected")


def set_status(ticket, status):
    """更新工单状态"""
    ticket["status"] = status


def record_review(ticket, reviewer):
    """保存审核记录"""
    ticket["history"].append((reviewer["id"], ticket["status"]))


def notify(ticket):
    """发送通知"""
    ticket["outbox"].append(ticket["status"])
