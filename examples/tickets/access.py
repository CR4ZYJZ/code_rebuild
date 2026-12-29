def check_permission(user, ticket):
    """校验审核权限"""
    return "reviewer" in read_roles(user) and user["team"] == ticket["team"]


def read_roles(user):
    """读取用户角色"""
    return user["roles"]
