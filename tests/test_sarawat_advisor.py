import datetime
import runpy
import sys
import unittest
from types import SimpleNamespace as Obj
from unittest.mock import Mock, patch


class Advisor(unittest.TestCase):
    def setUp(self):
        self.day = "2026-01-02"
        self.db = Mock()
        self.db.get_value.return_value = self.day
        self.db.sql.return_value = [("Expense", 50), ("Income", -900)]
        self.guard = Mock()
        self.auth = Mock(return_value=True)
        self.sender = Mock()
        self.provider = Mock(model="fixture")
        self.provider.get_password.return_value = "fixture"
        decorate = lambda *a, **kw: lambda f:f
        self.flags = {}
        self.period = Mock()
        groups = {k:dict(state="equal") for k in ("rooms","tickets","majlis","hall")}
        self.result = dict(current=self.day,books=dict(verified=True, groups=groups,
            unknown=0,pending=0,other=0), payments=dict(groups),
            activity=dict(revenue=900,receipts=dict(total=dict(Cash=600,JIB=200,KURAIMI=0,ONE_CASH=0,other=0,total=800))))
        self.period.return_value=self.result
        self.report = dict(day=self.day,holds=["وردية مفتوحة"],occupied=1,
            rows=[dict(unit="123",stay="fixture-id",stay_status="Checked In",due=0,credit=0,
                       discount=0,allowance=0,offered=0,folios=1,discrepancies=0)])
        mods = {"frappe":Obj(whitelist=decorate,db=self.db,flags=self.flags,
                              throw=Mock(side_effect=PermissionError),PermissionError=PermissionError),
                "kamra.authz":Obj(require_perm=decorate,is_agent_identity=lambda:False),
                "kamra.sarawat_daily":Obj(COMPANY="test",_report=lambda *a:self.report,period=self.period),
                "kamra.sarawat_manager":Obj(_valid=self.auth,panel=lambda p:dict(hr=None)),
                "kamra.sarawat_departures":Obj(_now=datetime.datetime.now,
                    _active_estimates=lambda ids:{s:dict(due=753) for s in ids}),
                "kamra.sarawat_monitor":Obj(_guard=self.guard,_provider=lambda p:self.provider),
                "kamra.sarawat_custody":Obj(overview=lambda p:dict(rows=[])),
                "requests":Obj(post=self.sender)}
        patches=patch.dict(sys.modules,mods)
        patches.start()
        self.addCleanup(patches.stop)
        self.api=runpy.run_path("kamra/sarawat_advisor.py")

    def ask(self, text, smart=0):
        return self.api["inquiry"]("fixture",text,smart)

    def test_close_evidence(self):
        for rows, phrase in [([], "لم يظهر"), ([{},{}], "أكثر من سجل"),
                             ([dict(status="Draft",name="D")], "مسودة"),
                             ([dict(status="Completed with Warnings",name="W")], "تحذيرات")]:
            sys.modules["frappe"].get_list = Mock(return_value=rows)
            self.assertIn(phrase, self.api["_close_evidence"]("fixture",self.day))
        sys.modules["frappe"].get_list = Mock(side_effect=PermissionError)
        self.assertIn("غير مؤكدة",self.api["_close_evidence"]("fixture",self.day))

    def test_previous_day_review(self):
        sys.modules["frappe"].get_list = Mock(return_value=[dict(name="AUD-1",status="Completed")])
        guard = Mock(return_value=["مرجع حوالة متكرر"])
        custody = Mock(return_value=dict(rows=[]))
        sys.modules["kamra.sarawat_custody"].overview = custody
        with patch.dict(self.api["inquiry"].__globals__,red_flags=guard):
            msg = self.ask("راجع إقفال أمس",smart=1)
        self.period.assert_called_once_with("fixture","2026-01-01","2026-01-01")
        guard.assert_called_once_with("fixture","2026-01-01","2026-01-01")
        custody.assert_called_once_with("fixture")
        for phrase in ("AUD-1 · مكتمل","مراجعة يوم العمل السابق","مرجع حوالة متكرر","تحصيل الأنشطة","إيراد الأنشطة"):
            self.assertIn(phrase,msg)
        self.sender.assert_not_called()

    def test_owner_before_reads(self):
        self.guard.side_effect=PermissionError
        with self.assertRaises(PermissionError):
            self.ask("ملخص اليوم",1)
        self.db.get_value.assert_not_called()
        self.sender.assert_not_called()

    def test_agent_blocked(self):
        self.flags["kamra_agent_call"]=True
        with self.assertRaises(PermissionError):
            self.ask("التحصيل")

    def test_summary(self):
        result=self.ask("ملخص اليوم")
        for item in ["800","900","850","753","وردية مفتوحة","تعذرت قراءة سجلات الموارد"]:
            self.assertIn(item,result)
        self.sender.assert_not_called()
        for call in self.db.sql.call_args_list:
            self.assertTrue(call.args[0].strip().startswith("SELECT"))

    def test_ledger_not_equal_even_at_zero_delta(self):
        self.result["payments"]["rooms"]=dict(state="review",amount=300,ledger=300)
        self.assertIn("راجع السندات",self.ask("دقق"))
        self.result["books"]["verified"]=False
        self.assertIn("تعذر إثبات",self.ask("طابق"))

    def test_due(self):
        self.assertIn("753",self.ask("غرفة ١٢٣"))
        self.assertNotIn("753",self.ask("غرفة ١٢٤"))
        self.assertIn("2026-01-01",self.ask("كم حصلنا امس"))

    def test_unavailable(self):
        self.period.side_effect=RuntimeError("private")
        answer=self.ask("كم حصلنا")
        self.assertIn("تعذرت القراءة",answer)
        self.assertNotIn("private",answer)

    def test_model_cannot_emit_figures_or_commands(self):
        self.sender.return_value.status_code=200
        self.sender.return_value.json.return_value={"choices":[{"message":{"content":"money,DELETE,99999"}}]}
        text=self.ask("كيف كان الأداء",1)
        self.assertIn("800",text)
        self.assertNotIn("99999",text)
        self.assertNotIn("DELETE",text)
        self.assertNotIn("fixture-id",str(self.sender.call_args))
        self.assertNotIn("tools",self.sender.call_args.kwargs["json"])

    def test_no_duplicate_collection(self):
        t=dict(phase="approved",room="123",source="",amount=50,currency="YER",provider="JIB",reference="abc")
        row=dict(day=self.day,session="x",cashier="desk",state="received",received=700,
                 voucher="JV-x",transfers=[t,t],collection=dict(total=700,cash=700,due=0,review=True))
        answer=" ".join(self.api["_shifts"]([row],self.day,""))
        for item in ["مرجع متكرر","مطلوب تسليمه 0","JV-x","التحصيل 700"]:
            self.assertIn(item,answer)

    def test_explanation_does_not_assume_advances(self):
        self.result["activity"].update(advances=350)
        self.result["books"]["groups"]["rooms"]["amount"]=900
        self.result["activity"]["receipts"]["rooms"]=dict(total=800)
        msg=self.ask("فسّر فرق التحصيل والإيراد")
        self.assertIn("أقل من إيراد الأنشطة بمبلغ 100",msg)
        self.assertIn("الفرق -100",msg)
        self.assertIn("350",msg)
        self.assertIn("لا يثبت",msg)

    def test_priorities_are_short(self):
        answer=self.ask("أولويات اليوم")
        self.assertIn("أولويات المراجعة",answer)
        self.assertIn("وردية مفتوحة",answer)
        self.assertNotIn("fixture-id",answer)
        self.assertIn("753",answer)

    def test_missing_room_estimate_never_becomes_zero(self):
        from kamra.sarawat_insights import room_summary
        rows=[dict(unit=i,stay=i,stay_status="Checked In",credit=50) for i in range(3)]
        estimates={0:dict(due=50),1:dict(due=300)}
        lines=room_summary(rows, estimates)
        self.assertIn("غير مكتمل",lines[0])
        self.assertNotIn("350",str(lines))
        estimates[2]=dict(due=-10)
        lines=room_summary(rows,estimates)
        self.assertIn("350",lines[0])
        self.assertLess(lines[1].index("300"),lines[1].index("50"))

    def test_shift_risk_order_and_closed_zero(self):
        from kamra.sarawat_insights import shift_priorities
        row=dict(day=self.day,transfers=[],cashier="desk",state="open",collection=dict(due=600,review=False))
        late=dict(row,state="pending",day="2026-01-01",requested=True)
        paid=dict(row,state="received",cashier="paid",collection=dict(due=0,review=False))
        urgent,later=shift_priorities([row,paid,late],self.day)
        self.assertIn("طابق النقد فعليًا",urgent[0])
        self.assertIn("تقديريًا",later[0])
        self.assertNotIn("paid",str(urgent+later))

    def test_unverified_gl_or_missing_sector(self):
        from kamra.sarawat_insights import ledger_alerts
        self.assertTrue(ledger_alerts(dict(verified=False),{}))
        self.assertTrue(ledger_alerts(self.result["books"],{}))
        self.assertFalse(ledger_alerts(self.result["books"],self.result["payments"]))


    def cash_rows(self):
        row = dict(cashier="AYMEN", session="a", day=self.day, state="open",
                   received=0, voucher="", transfers=[], collection=dict(review=False,total=46000,cash=46000,due=46000))
        rows = [row, dict(row,session="b",day="2026-01-01",state="received",received=32000,
                voucher="entry",collection=dict(review=False,total=32000,cash=32000,due=0))]
        sys.modules["kamra.sarawat_custody"].overview=lambda p:dict(rows=rows)
        return rows

    def test_plain_yemeni(self):
        self.cash_rows()
        for q in ("تاكد من عمل ايمن ما ادخل وما المتبقي", "كم باقي على أيمن؟","ايش سلّم أيمن اليوم؟","كم بقى مع ايمن"):
            msg=self.ask(q)
            self.assertTrue(msg.startswith("المتبقي على أيمن للتسليم 46,000"),msg)
            self.assertIn("تقديري", msg.split("\n\n")[0])
            self.assertNotIn("32,000",msg)
        self.period.assert_not_called()

    def test_prior_day_not_today(self):
        self.cash_rows()
        msg=self.ask("ايش سلم ايمن امس")
        self.assertIn("استُلم من العهدة 32,000",msg)
        self.assertNotIn("46,000",msg)

    def test_uncertain_cash(self):
        rows=self.cash_rows()
        rows[0]["collection"]["due"]=None
        self.assertIn("لا أستطيع تأكيد", self.ask("كم باقي على ايمن"))
        rows.append(rows[0])
        self.assertIn("أوقفت الجمع",self.ask("كم باقي على ايمن"))

    def test_clarify_before_reporting(self):
        self.assertIn("أي موظف",self.ask("كم باقي عليه؟"))
        self.assertIn("أي يوم",self.ask("ايمن كم سلم يوم 30"))
        self.assertIn("لم أجد",self.ask("كم باقي على أيمن"))

    def test_account_employee_by_month(self):
        row = dict(cashier="ABDO", session="x", day="2026-01-01",state="pending",
                   received=0, voucher="", transfers=[],collection=dict(review=False,total=500,cash=400,due=400,JIB=100))
        sys.modules["kamra.sarawat_custody"].overview=lambda p:dict(rows=[row,dict(row,cashier="AYMEN",session="y")])
        msg=self.ask("حاسب لي عبدالواحد من بداية الشهر")
        self.assertIn("بانتظار تسليم نقدي 400",msg)
        self.assertIn("جيب 100",msg)
        self.assertNotIn("AYMEN",msg)
        self.assertIn("لم أحدد",self.ask("حاسب موظف مجهول"))
        self.sender.assert_not_called()

    def test_daily(self):
        row = dict(cashier="AYMEN", session="a", day="2026-01-01", closed="12:00",
                   state="review", variance=-1, opening=1, closing_expected=48001, counted=48000,
                   received=0, voucher="", transfers=[],
                   collection=dict(review=False, total=48000,cash=48000,due=None))
        sys.modules["kamra.sarawat_custody"].overview = lambda p:dict(rows=[row,dict(row, cashier="ABDO",
            day=self.day,state="pending",variance=0)])
        answer = self.ask("أداء الاستقبال أمس")
        self.assertIn("48,001",answer)
        self.assertIn("ABDO · لا توجد وردية",answer)
        self.assertNotIn("AYMEN",self.ask("اخطاء عبده اليوم"))
        self.assertIn("بانتظار تسليم",self.ask("أداء عبده اليوم"))
        self.assertIn("48,001",self.ask("ليش مطابقة أيمن غير مكتملة"))
        self.sender.assert_not_called()

    def test_dates(self):
        from kamra.sarawat_followup import windows
        self.assertEqual(windows("مقارنه الاسبوع",self.day),[("2025-12-27",self.day),("2025-12-20","2025-12-26")])
        with self.assertRaises(ValueError):
            windows("٣١/٢/٢٠٢٥",self.day)

    def test_independent_comparison(self):
        summary = Mock(side_effect=[self.result["activity"], ValueError()])
        self.db.sql.side_effect = [[("Income",-900),("Expense",100)],[("Income",-600)]]
        daily = sys.modules["kamra.sarawat_daily"]
        daily._books = Mock(return_value={})
        daily.ROOM_CODES = ["DBL"]
        with patch.dict(sys.modules,{"kamra.sarawat_activity":Obj(activity=summary)}):
            result = self.ask("مقارنة الأسبوع")
        self.assertIn("صافي الدفتر 200", result)
        self.assertIn("تعذرت قراءة أنشطة", result)
        self.assertEqual(result.count("تحصيل الأنشطة"), 1)

    def test_dashboard(self):
        row = dict(cashier="AYMEN", day=self.day, shift_no=1, closed="12:00",
                   state="review", variance=-1, voucher="", transfers=[],
                   collection=dict(review=False, total=48000,cash=48000,due=None))
        sys.modules["kamra.sarawat_custody"].overview = lambda p:dict(rows=[row,
            dict(row,state="received",cashier="ABDO",voucher="JV-1",variance=0),
            dict(row,state="pending",day="2026-01-01",variance=0,collection=dict(row["collection"],due=100))])
        result = self.api["snapshot"]("fixture")
        self.assertEqual(result["ledger"]["net"],850)
        self.assertIn("-1",result["desk"]["issues"][0])
        self.assertIn("JV-1",result["desk"]["done"][0])
        self.assertIn("100",result["desk"]["follow"][0])
        self.db.set_value.assert_not_called()
        self.sender.assert_not_called()
        self.flags["kamra_agent_call"]=True
        with self.assertRaises(PermissionError):
            self.api["snapshot"]("fixture")

    def test_zero_shift_still_visible(self):
        from kamra.sarawat_insights import shift_priorities
        row = dict(day=self.day,transfers=[],cashier="desk",state="open",
                   collection=dict(due=0,review=False,pending=150,approved=0))
        urgent,later = shift_priorities([row],self.day)
        self.assertIn("مفتوحة",later[0])
        self.assertNotIn("0 ريال",later[0])
        self.assertIn("150",urgent[0])
        self.assertNotIn("الترحيل",urgent[0])

    def test_spoken_discount_followup(self):
        import kamra.sarawat_daily as daily
        self.day="2026-12-31"
        self.db.get_value.return_value=self.day
        def period(prop,start,end,trace):
            self.assertEqual((start,end),("2026-12-30",)*2)
            trace.update(cuts=[("a",7500),("b",7250)],discounts=14750)
            return dict(current=self.day)
        daily._period_read=period
        rows=[Obj(stay=k,folio=k,serial="ref"+k,unit=k,value=v,reason="تسوية",requester="طالب",approver="مالك",
                  reason_code=None,decision_note=None) for k,v in [("a",7500),("b",7250)]]
        self.db.sql.return_value=rows
        for raw in ["الـ14750","١٤٬٧٥٠","14,750"]:
            reply=self.ask("طيب "+raw+" من خصمها وليش؟ بتاريخ 2026-12-30")
            for token in ["14,750","7,500","7,250","طلبه طالب","اعتمده مالك","تسوية","refa","refb"]:
                self.assertIn(token,reply)
        self.assertIn("أي يوم",self.ask("طيب الـ14750 من خصمها وليش؟"))
        self.assertIn("لا يحدد",self.ask("مين خصم 14000 يوم 30"))
        rows.pop()
        self.assertIn("لم تتطابق",self.ask("من خصمها امس"))
        self.sender.assert_not_called()
