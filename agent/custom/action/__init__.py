from importlib import import_module

ACTION_MODULES: tuple[str, ...] = (
    "check_one_click_domination_cost",
    "check_remaining_count",
)


def register_all() -> None:
    for module_name in ACTION_MODULES:
        import_module(f"{__name__}.{module_name}")


__all__ = ["register_all"]
