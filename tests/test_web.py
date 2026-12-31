from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
import http.client,unittest,re
from urllib.parse import urlencode
from appointment_desk.store import Store
from appointment_desk.web import Server

class WebTests(unittest.TestCase):
    def setUp(self):
        self.tmp=TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.s=Store(Path(self.tmp.name)/"web.db");self.service=self.s.add_service("Consultation",30)
        self.server=Server(self.s,0);self.port=self.server.server_port
        self.thread=Thread(target=self.server.serve_forever,daemon=True);self.thread.start()
        self.addCleanup(self.server.server_close);self.addCleanup(self.server.shutdown)
    def request(self,method,path,data=None,headers=None):
        c=http.client.HTTPConnection("127.0.0.1",self.port,timeout=3)
        h=headers or {};body=None
        if data is not None:body=urlencode(data);h={"Content-Type":"application/x-www-form-urlencoded",**h}
        c.request(method,path,body,headers=h);r=c.getresponse();result=(r.status,r.read().decode(),dict(r.getheaders()));c.close();return result
    def valid(self,**kwargs):return {"csrf":self.server.csrf,**kwargs}
    def create(self,**kwargs):
        d={"client":"<script>alert(1)</script>","service":self.service,"day":"2027-01-05","start":"09:00",**kwargs}
        return self.request("POST","/create",self.valid(**d))
    def test_dashboard_and_booking_full_http_flow(self):
        code,body,h=self.request("GET","/");self.assertEqual(code,200);self.assertIn("Schedule",body);self.assertIn("default-src 'none'",h["Content-Security-Policy"])
        code,body,_=self.request("GET","/new?day=2027-01-05");self.assertEqual(code,200);self.assertIn("09:00",body)
        code,_,h=self.create();self.assertEqual(code,303);location=h["Location"]
        code,body,_=self.request("GET",location);self.assertEqual(code,200);self.assertNotIn("<script>alert(1)</script>",body);self.assertIn("&lt;script&gt;",body)
        self.assertEqual(self.create()[0],409)
        self.assertEqual(self.request("POST","/reschedule",self.valid(id=1,version=1,day="2027-01-05",start="10:00"))[0],303)
        self.assertEqual(self.request("POST","/status",self.valid(id=1,version=1,status="cancelled"))[0],409)
        self.assertEqual(self.request("POST","/status",self.valid(id=1,version=2,status="cancelled"))[0],303)
        self.assertIn("Cancelled",self.request("GET",location)[1]);self.assertEqual(self.create()[0],303)
    def test_csrf_origin_and_host(self):
        self.assertEqual(self.request("POST","/create",{"csrf":"bad"})[0],403)
        self.assertEqual(self.request("POST","/create",self.valid(),{"Origin":"https://evil.example"})[0],403)
        self.assertEqual(self.request("GET","/",headers={"Host":"evil.example"})[0],403)
        self.assertEqual(self.request("POST","/create",self.valid(),{"Sec-Fetch-Site":"cross-site"})[0],403)
        self.assertEqual(self.s.appointments(),[])
    def test_bounded_and_non_mutating_gets(self):
        self.assertEqual(self.request("GET","/create?client=Jane")[0],404)
        self.assertEqual(self.request("POST","/create",self.valid(client="A"*17000))[0],413)
        self.assertEqual(self.request("GET","/?day=2027-01-05&day=2027-01-06")[0],400)
        self.assertEqual(self.request("GET","/?day=not-a-date")[0],400)
        self.assertEqual(self.s.appointments(),[])
    def test_csv_escaping_and_excludes_contact(self):
        self.assertEqual(self.create(client="=2+2",contact="private@example.invalid")[0],303)
        code,body,h=self.request("GET","/export?day=2027-01-05")
        self.assertEqual(code,200);self.assertIn("'=2+2",body);self.assertNotIn("private@",body);self.assertIn("attachment",h["Content-Disposition"])
    def test_service_create_archive(self):
        self.assertEqual(self.request("POST","/service",self.valid(name="Review",duration=60))[0],303)
        self.assertIn("Review",self.request("GET","/services")[1])
        self.assertEqual(self.request("POST","/archive",self.valid(id=2))[0],303)
        self.assertNotIn("Review",self.request("GET","/new")[1])
    def test_local_only(self):self.assertEqual(self.server.server_address[0],"127.0.0.1")
