from odoo.exceptions import AccessError, UserError
from odoo.fields import Date
from odoo.tests import TransactionCase, new_test_user, tagged


@tagged("post_install", "-at_install")
class TestCreateTimesheetTool(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.action = cls.env.ref("vykin.timesheet_action_create_mcp")
        cls.mcp_user = new_test_user(
            cls.env, login="mcp_timesheet", groups="base.group_user,hr_timesheet.group_hr_timesheet_user"
        )
        cls.employee = cls.env["hr.employee"].create({"name": "MCP employee", "user_id": cls.mcp_user.id})
        cls.project = cls.env["project.project"].create({"name": "Timesheet project", "allow_timesheets": True})
        cls.task = cls.env["project.task"].create({"name": "Timesheet task", "project_id": cls.project.id})

    def _run(self, arguments, user=None):
        # The MCP reads the action in sudo mode and runs the tool as the calling user.
        action = self.action.with_user(user or self.mcp_user).sudo()
        return action._ai_tool_run(self.env["account.analytic.line"], arguments, {})

    def test_creates_line_for_the_mcp_user_employee(self):
        result = self._run({"task_id": self.task.id, "unit_amount": 1.5})
        line = self.env["account.analytic.line"].browse(result["id"])
        self.assertEqual(line.task_id, self.task)
        self.assertEqual(line.project_id, self.project)
        self.assertEqual(line.employee_id, self.employee)
        self.assertEqual(line.unit_amount, 1.5)
        self.assertEqual(line.name, self.task.name)

    def test_date_defaults_to_today(self):
        result = self._run({"task_id": self.task.id, "unit_amount": 1})
        line = self.env["account.analytic.line"].browse(result["id"])
        self.assertEqual(line.date, Date.context_today(line))

    def test_accepts_date_and_description(self):
        result = self._run({"task_id": self.task.id, "unit_amount": 2, "date": "2026-11-13", "name": "Review"})
        line = self.env["account.analytic.line"].browse(result["id"])
        self.assertEqual(str(line.date), "2026-11-13")
        self.assertEqual(line.name, "Review")

    def test_rejects_user_without_employee(self):
        user = new_test_user(
            self.env, login="mcp_no_employee", groups="base.group_user,hr_timesheet.group_hr_timesheet_user"
        )
        before = self.env["account.analytic.line"].search_count([])
        with self.assertRaises(UserError):
            self._run({"task_id": self.task.id, "unit_amount": 1}, user=user)
        self.assertEqual(self.env["account.analytic.line"].search_count([]), before)

    def test_rejects_task_that_cannot_take_timesheets(self):
        no_timesheets = self.env["project.project"].create({"name": "No timesheets", "allow_timesheets": False})
        task = self.env["project.task"].create({"name": "Task", "project_id": no_timesheets.id})
        with self.assertRaises(UserError):
            self._run({"task_id": task.id, "unit_amount": 1})
        with self.assertRaises(UserError):
            self._run({"task_id": 0, "unit_amount": 1})
        private = self.env["project.task"].create({"name": "No project"})
        with self.assertRaises(UserError):
            self._run({"task_id": private.id, "unit_amount": 1})

    def test_rejects_hours_out_of_range(self):
        before = self.env["account.analytic.line"].search_count([])
        for hours in (0, -1, 24.5, 1e9, float("nan"), float("inf")):
            with self.subTest(hours=hours), self.assertRaises(UserError):
                self._run({"task_id": self.task.id, "unit_amount": hours})
        self.assertEqual(self.env["account.analytic.line"].search_count([]), before)

    def test_accepts_a_full_day(self):
        result = self._run({"task_id": self.task.id, "unit_amount": 24})
        self.assertEqual(self.env["account.analytic.line"].browse(result["id"]).unit_amount, 24)

    def test_rejects_malformed_dates(self):
        before = self.env["account.analytic.line"].search_count([])
        for date in ("13/11/2026", "2026-11-13T10", "2026-13-45", "yesterday"):
            with self.subTest(date=date), self.assertRaises(UserError):
                self._run({"task_id": self.task.id, "unit_amount": 1, "date": date})
        self.assertEqual(self.env["account.analytic.line"].search_count([]), before)

    def test_access_rules_apply(self):
        user = new_test_user(self.env, login="mcp_no_timesheet_group", groups="base.group_user")
        self.env["hr.employee"].create({"name": "No group employee", "user_id": user.id})
        with self.assertRaises(AccessError):
            self._run({"task_id": self.task.id, "unit_amount": 1}, user=user)
