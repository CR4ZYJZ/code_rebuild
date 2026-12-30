"""Isolated runner for the built-in ticket checks and the selected pinned Django suites."""
import io
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch


class TicketWorkflow(unittest.TestCase):
    def setUp(self):
        self.user=dict(id=8,team=2,roles=["reviewer"])
        self.ticket=dict(team=2,status="open",history=[],outbox=[])

    def act(self,decision="approve"):
        from review import review_ticket
        return review_ticket(self.ticket,self.user,decision)

    def test_approve(self):
        self.assertEqual(self.act(),"approved")
        self.assertEqual(self.ticket["history"],[(8,"approved")])
        self.assertEqual(self.ticket["outbox"],["approved"])

    def test_reject(self):
        self.assertEqual(self.act("reject"),"rejected")
        self.assertEqual(self.ticket["outbox"],["rejected"])

    def test_permission_error_preserves_state(self):
        self.user["team"]=1
        with self.assertRaises(PermissionError):
            self.act()
        self.assertEqual(self.ticket,dict(team=2,status="open",history=[],outbox=[]))

    def test_dependency_rebound(self):
        with patch("review.approve_ticket",side_effect=RuntimeError("simulation")) as action:
            with self.assertRaisesRegex(RuntimeError,"simulation"):
                self.act()
            action.assert_called_once_with(self.ticket)
            self.assertEqual(self.ticket["history"],[])

    def test_notification_order_on_error(self):
        with patch("review.notify",side_effect=LookupError()) as notify:
            with self.assertRaises(LookupError):
                self.act()
            notify.assert_called_once_with(self.ticket)
            self.assertEqual(self.ticket["history"],[(8,"approved")])
            self.assertEqual(self.ticket["status"],"approved")

    def test_roles_hook(self):
        with patch("access.read_roles",return_value=[]):
            with self.assertRaises(PermissionError):
                self.act()


rows=[]


class Log(unittest.TextTestResult):
    def addSuccess(self,test):
        rows.append([test.id(),"ok"])
        super().addSuccess(test)

    def addSkip(self,test,reason):
        rows.append([test.id(),"skipped"])
        super().addSkip(test,reason)

    def addFailure(self,test,err):
        rows.append([test.id(),"failed"])
        super().addFailure(test,err)

    def addError(self,test,err):
        rows.append([test.id(),"error"])
        super().addError(test,err)

    def addSubTest(self,test,subtest,err):
        if err is not None:
            rows.append([test.id(),"failed"])
        super().addSubTest(test,subtest,err)


def main():
    project=sys.argv[1]
    root=Path.cwd()
    sys.path[:0]=[str(root),*sys.argv[2:]]
    def guard(event,args):
        if event.startswith(("socket.","subprocess.","os.system","os.exec","os.spawn")):
            raise RuntimeError("Restricted probe")
    sys.addaudithook(guard)
    log=io.StringIO()
    runner=unittest.TextTestRunner(resultclass=Log,verbosity=0,stream=log)
    if project=="tickets":
        import review
        if Path(review.__file__).resolve()!=root/"review.py":
            raise ValueError("Wrong ticket fixture")
        result=runner.run(unittest.defaultTestLoader.loadTestsFromTestCase(TicketWorkflow))
    elif project=="django":
        import django
        from django.conf import settings
        if Path(django.__file__).resolve()!=root/"django/__init__.py":
            raise ValueError("Wrong Django fixture")
        settings.configure(INSTALLED_APPS=["pagination"],USE_TZ=False,USE_I18N=False,
            SECRET_KEY="temporary-test-setting",DEFAULT_AUTO_FIELD="django.db.models.AutoField",
            DATABASES={"default":{"ENGINE":"django.db.backends.sqlite3","NAME":":memory:"}})
        django.setup()
        from django.test.runner import DiscoverRunner
        harness=DiscoverRunner(verbosity=0,interactive=False)
        harness.setup_test_environment()
        config=harness.setup_databases()
        try:
            labels=["pagination.tests","utils_tests.test_inspect","utils_tests.test_functional"]
            suite=unittest.defaultTestLoader.loadTestsFromNames(labels)
            result=runner.run(suite)
        finally:
            harness.teardown_databases(config)
            harness.teardown_test_environment()
    else:
        raise ValueError
    if not result.wasSuccessful():
        print(log.getvalue()[-2000:],file=sys.stderr)
    print(json.dumps(dict(rows=rows,ran=result.testsRun,ok=result.wasSuccessful())))


if __name__=="__main__":
    main()
