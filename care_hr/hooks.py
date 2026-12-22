def post_init_hook(env):
    """Number the staff who were in Odoo before this add-on."""
    env["hr.employee"].with_context(active_test=False).search([("staff_number", "=", False)], order="id")._assign_staff_number()
