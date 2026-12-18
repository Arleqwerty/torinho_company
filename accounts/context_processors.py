from .models import ModuleKey
from .permissions import has_module_permission


def navigation_context(request):
    user = getattr(request, "user", None)
    if not getattr(user, "is_authenticated", False):
        return {"can_view": {}}

    can_view = {m: has_module_permission(user, m, "view") for m in ModuleKey.values}
    return {
        "can_view": can_view,
        "role_label": user.get_role_display(),
    }
