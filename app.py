#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Academic ⇄ Finance · XML Lab
Chủ đề 13 – Tích hợp ứng dụng sử dụng XML, XSD và XSLT
Sinh viên: Trần Văn Hoàng – B24DCCC130 – PTIT

Luồng tích hợp (pipeline) gồm 6 bước:
  1. Parse XML          – XML Parser kiểm tra tài liệu well-formed
  2. Academic XSD       – kiểm tra cấu trúc, kiểu dữ liệu, ràng buộc (validity)
  3. Quy tắc nghiệp vụ  – các quy tắc XSD không biểu diễn được (BR-01..BR-04)
  4. XSLT               – chuyển Academic XML -> Finance XML
  5. Finance XSD        – kiểm tra kết quả chuyển đổi
  6. Đối soát số tiền   – kiểm tra phép tính trên hóa đơn Finance (BR-05)

Cách chạy (chỉ cần: pip install lxml):
  python app.py                       giao diện web  http://127.0.0.1:8013
  python app.py --batch               chạy toàn bộ XML mẫu, ghi kết quả vào output/
  python app.py --check FILE.xml      chạy pipeline cho một tệp
  python app.py --export B24DCCC130   xuất Academic XML mẫu ra màn hình
"""
import argparse
import json
import re
import sys
import threading
import time
import webbrowser
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from lxml import etree

ROOT = Path(__file__).resolve().parent
XSD_ACADEMIC = ROOT / "schemas" / "academic.xsd"
XSD_FINANCE = ROOT / "schemas" / "finance.xsd"
XSLT_FILE = ROOT / "xslt" / "academic_to_finance.xslt"
DATA = ROOT / "data"
OUTPUT = ROOT / "output"
EXPORTED = DATA / "exported"

NS_A = "http://ptit.edu.vn/academic"
NS_F = "http://ptit.edu.vn/finance"
NSMAP_A = {"a": NS_A}
NSMAP_F = {"f": NS_F}
MAX_CREDITS = 24
LOCK = threading.Lock()

# --------------------------------------------------------------------------
# Dữ liệu danh mục (mô phỏng CSDL học vụ) – dùng cho BR-03 và chức năng xuất XML
# --------------------------------------------------------------------------
CATALOG = {
    "INT1306": ("Cấu trúc dữ liệu và giải thuật", 3, "480000"),
    "INT1313": ("Cơ sở dữ liệu", 3, "480000"),
    "INT1332": ("Lập trình hướng đối tượng", 3, "480000"),
    "INT1336": ("Mạng máy tính", 3, "480000"),
    "INT1340": ("Nhập môn công nghệ phần mềm", 3, "450000"),
    "INT1434": ("Lập trình web", 3, "520000"),
    "INT1448": ("Tích hợp hệ thống", 3, "520000"),
    "INT1450": ("Thực hành lập trình Python", 2, "560000"),
    "BAS1201": ("Giải tích 1", 3, "400000"),
    "BAS1204": ("Xác suất thống kê", 2, "400000"),
    "BAS1217": ("Toán rời rạc 1", 3, "400000"),
    "ELE1330": ("Xử lý tín hiệu số", 3, "450000"),
    "SKD1108": ("Kỹ năng làm việc nhóm", 1, "350000"),
    "MAN1201": ("Kinh tế vi mô", 2, "380000"),
}
SEMESTERS = [
    ("20261", "Học kỳ 1 năm học 2026-2027"),
    ("20252", "Học kỳ 2 năm học 2025-2026"),
    ("20251", "Học kỳ 1 năm học 2025-2026"),
]
STUDENT_PRESETS = [
    ("B24DCCC130", "Trần Văn Hoàng", "b24dccc130@stu.ptit.edu.vn", "Công nghệ thông tin"),
    ("B24DCCN045", "Lê Thu Hà", "b24dccn045@stu.ptit.edu.vn", "Công nghệ thông tin"),
    ("B24DCAT087", "Phạm Quốc Bảo", "b24dcat087@stu.ptit.edu.vn", "An toàn thông tin"),
    ("B23DCKH112", "Nguyễn Minh Châu", "b23dckh112@stu.ptit.edu.vn", "Khoa học máy tính"),
    ("B24DCDT201", "Vũ Hải Đăng", "b24dcdt201@stu.ptit.edu.vn", "Kỹ thuật điện tử viễn thông"),
]
SOURCES = {
    "academic.xsd": XSD_ACADEMIC,
    "finance.xsd": XSD_FINANCE,
    "academic_to_finance.xslt": XSLT_FILE,
}
GROUPS = [
    ("valid", "data/valid", "Hợp lệ"),
    ("invalid", "data/invalid", "Không hợp lệ"),
    ("rules", "data/business_rules", "Hợp lệ XSD – vi phạm nghiệp vụ"),
]
STEP_DEFS = [
    ("parse", "Parse XML", "XML Parser kiểm tra well-formed"),
    ("xsd_a", "Academic XSD", "Cấu trúc · kiểu dữ liệu · ràng buộc"),
    ("rules", "Quy tắc nghiệp vụ", "Phần ngoài khả năng của XSD"),
    ("xslt", "XSLT", "Academic → Finance"),
    ("xsd_f", "Finance XSD", "Kiểm tra kết quả chuyển đổi"),
    ("recon", "Đối soát số tiền", "Σ Amount = TotalAmount"),
]

HINTS = [
    (r"This element is not expected", "Sai thứ tự hoặc thiếu phần tử bắt buộc (xs:sequence)."),
    (r"Missing child element", "Thiếu phần tử con bắt buộc."),
    (r"Duplicate key-sequence", "Vi phạm xs:unique: giá trị bị trùng trong cùng tài liệu."),
    (r"No matching global declaration", "Phần tử gốc/namespace không được lược đồ khai báo."),
    (r"is required but missing", "Thiếu thuộc tính bắt buộc (use=\"required\")."),
    (r"is not accepted by the pattern", "Giá trị không khớp biểu thức chính quy (xs:pattern)."),
    (r"maxInclusive|minInclusive|minExclusive|maxExclusive", "Giá trị nằm ngoài miền cho phép (facet min/max)."),
    (r"is not an element of the set", "Giá trị không thuộc danh sách cho phép (xs:enumeration)."),
    (r"is not a valid value of the atomic type", "Giá trị sai kiểu dữ liệu hoặc vi phạm facet của kiểu."),
    (r"Opening and ending tag mismatch", "Thẻ đóng không khớp thẻ mở – XML không well-formed."),
    (r"Premature end of data|Document is empty|Start tag expected", "Tài liệu thiếu/rỗng hoặc không phải XML."),
]


def parser():
    return etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False, huge_tree=False)


def clean(msg):
    return (msg or "").replace("{%s}" % NS_A, "a:").replace("{%s}" % NS_F, "f:").strip()


def hint_for(msg):
    for pat, text in HINTS:
        if re.search(pat, msg or ""):
            return text
    return ""


def log_errors(log):
    out = []
    for e in log:
        out.append({
            "line": e.line,
            "column": e.column,
            "message": clean(e.message),
            "path": e.path or "",
            "hint": hint_for(e.message),
        })
    return out


def stamp():
    return datetime.now(timezone(timedelta(hours=7))).isoformat(timespec="seconds")


# --------------------------------------------------------------------------
# Quy tắc nghiệp vụ nằm ngoài khả năng của XSD
# --------------------------------------------------------------------------
def business_rules(root):
    ns = NSMAP_A
    rules = []

    def add(rid, title, ok, detail, line=None):
        rules.append({"id": rid, "title": title, "status": "pass" if ok else "fail",
                      "detail": detail, "line": line})

    courses = root.xpath("a:Courses/a:Course", namespaces=ns)
    total = sum(int(c.xpath("string(a:Credits)", namespaces=ns)) for c in courses)
    add("BR-01", "Tổng tín chỉ trong học kỳ ≤ %d" % MAX_CREDITS, total <= MAX_CREDITS,
        "Tổng tín chỉ đăng ký = %d (%s trần %d)." % (total, "trong" if total <= MAX_CREDITS else "vượt", MAX_CREDITS),
        None if total <= MAX_CREDITS else root.xpath("a:Courses", namespaces=ns)[0].sourceline)

    sid = root.xpath("string(a:Semester/a:SemesterId)", namespaces=ns).strip()
    sname = root.xpath("string(a:Semester/a:SemesterName)", namespaces=ns).strip()
    expected = "Học kỳ %s năm học %s-%d" % (sid[4:5], sid[:4], int(sid[:4]) + 1) if len(sid) == 5 and sid.isdigit() else "?"
    add("BR-02", "SemesterId khớp SemesterName", sname == expected,
        "Khớp: «%s»." % sname if sname == expected else "SemesterId %s tương ứng «%s» nhưng tài liệu ghi «%s»." % (sid, expected, sname),
        None if sname == expected else root.xpath("a:Semester", namespaces=ns)[0].sourceline)

    problems, first_line = [], None
    for c in courses:
        code = c.xpath("string(a:CourseId)", namespaces=ns).strip()
        name = c.xpath("string(a:CourseName)", namespaces=ns).strip()
        credits = int(c.xpath("string(a:Credits)", namespaces=ns))
        price = Decimal(c.xpath("string(a:TuitionPerCredit)", namespaces=ns).strip())
        ref = CATALOG.get(code)
        if ref is None:
            problems.append("%s không có trong danh mục" % code)
        else:
            if name != ref[0]:
                problems.append("%s sai tên (danh mục: «%s»)" % (code, ref[0]))
            if credits != ref[1]:
                problems.append("%s sai tín chỉ (danh mục: %d)" % (code, ref[1]))
            if price != Decimal(ref[2]):
                problems.append("%s sai đơn giá %s (danh mục: %s)" % (code, price, ref[2]))
        if problems and first_line is None:
            first_line = c.sourceline
    add("BR-03", "Học phần khớp danh mục (tên, tín chỉ, đơn giá)", not problems,
        "Tất cả %d học phần khớp danh mục." % len(courses) if not problems else "; ".join(problems) + ".", first_line)

    status = root.get("status")
    add("BR-04", "Chỉ đăng ký APPROVED mới được lập hóa đơn", status == "APPROVED",
        "Trạng thái = %s." % status, None if status == "APPROVED" else root.sourceline)
    return rules


def reconcile(fin, acad):
    ns = NSMAP_F
    checks = []

    def add(rid, title, ok, detail):
        checks.append({"id": rid, "title": title, "status": "pass" if ok else "fail", "detail": detail})

    bad, sum_amt, sum_q = [], Decimal(0), 0
    lines = fin.xpath("f:LineItems/f:Line", namespaces=ns)
    for ln in lines:
        q = int(ln.xpath("string(f:Quantity)", namespaces=ns))
        u = Decimal(ln.xpath("string(f:UnitPrice)", namespaces=ns))
        a = Decimal(ln.xpath("string(f:Amount)", namespaces=ns))
        sum_amt += a
        sum_q += q
        if q * u != a:
            bad.append("dòng %s: %s×%s≠%s" % (ln.get("no"), q, u, a))
    add("RC-01", "Amount = Quantity × UnitPrice (từng dòng)", not bad,
        "Đúng cho %d dòng." % len(lines) if not bad else "; ".join(bad))
    total = Decimal(fin.xpath("string(f:Summary/f:TotalAmount)", namespaces=ns))
    add("RC-02", "TotalAmount = Σ Amount", total == sum_amt, "TotalAmount = %s ; Σ Amount = %s." % (total, sum_amt))
    tq = int(fin.xpath("string(f:Summary/f:TotalQuantity)", namespaces=ns))
    add("RC-03", "TotalQuantity = Σ Quantity", tq == sum_q, "TotalQuantity = %d ; Σ Quantity = %d." % (tq, sum_q))
    n_src = len(acad.xpath("a:Courses/a:Course", namespaces=NSMAP_A))
    add("RC-04", "Số dòng hóa đơn = số học phần nguồn", n_src == len(lines), "%d học phần → %d dòng." % (n_src, len(lines)))
    same = (fin.xpath("string(f:Customer/f:CustomerCode)", namespaces=ns) == acad.xpath("string(a:Student/a:StudentId)", namespaces=NSMAP_A)
            and fin.get("sourceRegistrationId") == acad.get("registrationId"))
    add("RC-05", "Mã khách hàng và mã đăng ký nguồn được bảo toàn", same, "CustomerCode/StudentId và sourceRegistrationId trùng nhau." if same else "Sai lệch định danh.")
    return checks


def invoice_view(fin):
    ns = NSMAP_F
    g = lambda p, el=fin: el.xpath("string(%s)" % p, namespaces=ns)
    return {
        "invoiceId": fin.get("invoiceId"), "sourceRegistrationId": fin.get("sourceRegistrationId"),
        "currency": fin.get("currency"), "issueDate": fin.get("issueDate"),
        "customer": {"code": g("f:Customer/f:CustomerCode"), "name": g("f:Customer/f:CustomerName"), "email": g("f:Customer/f:ContactEmail")},
        "period": {"code": fin.xpath("f:BillingPeriod/@code", namespaces=ns)[0], "name": g("f:BillingPeriod")},
        "lines": [{"no": ln.get("no"), "code": g("f:ItemCode", ln), "description": g("f:Description", ln),
                   "quantity": g("f:Quantity", ln), "unitPrice": g("f:UnitPrice", ln), "amount": g("f:Amount", ln)}
                  for ln in fin.xpath("f:LineItems/f:Line", namespaces=ns)],
        "totalQuantity": g("f:Summary/f:TotalQuantity"), "totalAmount": g("f:Summary/f:TotalAmount"),
        "status": g("f:PaymentStatus"),
    }


# --------------------------------------------------------------------------
# Pipeline
# --------------------------------------------------------------------------
def run_pipeline(data, strict=True):
    steps = {sid: {"id": sid, "name": n, "desc": d, "status": "skip", "ms": 0,
                   "message": "Bỏ qua vì bước trước đó thất bại.", "errors": [], "rules": []}
             for sid, n, d in STEP_DEFS}
    result = {"ok": False, "steps": [steps[s[0]] for s in STEP_DEFS], "finance_xml": None, "invoice": None}

    def finish(sid, status, message, t0, errors=None, rules=None):
        st = steps[sid]
        st.update(status=status, message=message, ms=round((time.perf_counter() - t0) * 1000, 1),
                  errors=errors or [], rules=rules or [])

    with LOCK:
        # 1. Parse
        t0 = time.perf_counter()
        xml_parser = parser()
        try:
            doc = etree.fromstring(data, xml_parser)
        except etree.XMLSyntaxError as ex:
            errs = log_errors(xml_parser.error_log) or [{"line": 0, "column": 0, "message": str(ex), "path": "", "hint": hint_for(str(ex))}]
            finish("parse", "fail", "Tài liệu không well-formed – parser dừng, chưa thể kiểm tra XSD.", t0, errs)
            return result
        if doc.getroottree().docinfo.doctype:
            finish("parse", "fail", "Tài liệu khai báo DOCTYPE/DTD – không được phép trong trao đổi Academic/Finance (chống tấn công XXE).", t0,
                   [{"line": 0, "column": 0, "message": "Phát hiện khai báo DOCTYPE.", "path": "",
                     "hint": "Xóa DOCTYPE; dữ liệu tích hợp chỉ dùng XSD, không dùng DTD/entity ngoài."}])
            return result
        finish("parse", "pass", "Tài liệu well-formed (đúng cú pháp XML).", t0)

        # 2. Academic XSD
        t0 = time.perf_counter()
        schema = etree.XMLSchema(etree.parse(str(XSD_ACADEMIC), parser()))
        try:
            valid = schema.validate(doc)
        except etree.LxmlError as ex:
            finish("xsd_a", "fail", "Không thể kiểm tra theo academic.xsd: %s" % ex, t0)
            return result
        if not valid:
            errs = log_errors(schema.error_log)
            finish("xsd_a", "fail", "Vi phạm %d ràng buộc của academic.xsd." % len(errs), t0, errs)
            return result
        finish("xsd_a", "pass", "Hợp lệ theo academic.xsd.", t0)

        # 3. Quy tắc nghiệp vụ
        t0 = time.perf_counter()
        rules = business_rules(doc)
        failed = [r for r in rules if r["status"] == "fail"]
        if failed:
            msg = "Vi phạm %d/%d quy tắc nghiệp vụ mà XSD không kiểm tra được." % (len(failed), len(rules))
            if strict:
                finish("rules", "fail", msg + " Pipeline dừng, không lập hóa đơn.", t0, rules=rules)
                return result
            finish("rules", "warn", msg + " (chế độ không chặn: vẫn chuyển đổi)", t0, rules=rules)
        else:
            finish("rules", "pass", "Đạt cả %d quy tắc nghiệp vụ." % len(rules), t0, rules=rules)

        # 4. XSLT
        t0 = time.perf_counter()
        try:
            xslt = etree.XSLT(etree.parse(str(XSLT_FILE), parser()), access_control=etree.XSLTAccessControl.DENY_ALL)
            out = xslt(doc)
            out_bytes = bytes(out)
            msgs = [{"line": 0, "column": 0, "message": clean(e.message), "path": "", "hint": ""} for e in xslt.error_log]
        except (etree.XSLTError, etree.XMLSyntaxError) as ex:
            finish("xslt", "fail", "Phép chuyển đổi XSLT lỗi: %s" % ex, t0)
            return result
        result["finance_xml"] = out_bytes.decode("utf-8")
        finish("xslt", "pass", "Đã tạo Finance XML (%d byte)." % len(out_bytes), t0, msgs)

        # 5. Finance XSD
        t0 = time.perf_counter()
        fin = etree.fromstring(out_bytes, parser())
        fschema = etree.XMLSchema(etree.parse(str(XSD_FINANCE), parser()))
        if not fschema.validate(fin):
            errs = log_errors(fschema.error_log)
            finish("xsd_f", "fail", "Finance XML vi phạm %d ràng buộc của finance.xsd." % len(errs), t0, errs)
            return result
        finish("xsd_f", "pass", "Hợp lệ theo finance.xsd.", t0)
        result["invoice"] = invoice_view(fin)

        # 6. Đối soát
        t0 = time.perf_counter()
        checks = reconcile(fin, doc)
        bad = [c for c in checks if c["status"] == "fail"]
        finish("recon", "fail" if bad else "pass",
               "Sai lệch %d/%d phép đối soát." % (len(bad), len(checks)) if bad else "Đạt cả %d phép đối soát." % len(checks),
               t0, rules=checks)
        result["ok"] = not bad and all(s["status"] != "fail" for s in result["steps"])
    return result


# --------------------------------------------------------------------------
# Xuất Academic XML từ dữ liệu đăng ký
# --------------------------------------------------------------------------
def build_academic_xml(student, semester, status, codes, reg_id=None, created=None):
    unknown = [c for c in codes if c not in CATALOG]
    if unknown:
        raise ValueError("Học phần không có trong danh mục: " + ", ".join(unknown))
    if not codes:
        raise ValueError("Chưa chọn học phần nào")
    q = lambda t: "{%s}%s" % (NS_A, t)
    if not reg_id:
        EXPORTED.mkdir(parents=True, exist_ok=True)
        seq = len(list(EXPORTED.glob("*.xml"))) + 1
        reg_id = "REG%s%04d" % (datetime.now().strftime("%Y%m%d"), seq)
    root = etree.Element(q("AcademicRegistration"), nsmap={"a": NS_A})
    root.set("registrationId", reg_id)
    root.set("createdAt", created or stamp())
    root.set("status", status)
    st = etree.SubElement(root, q("Student"))
    for tag, key in (("StudentId", "id"), ("FullName", "name"), ("Email", "email"), ("Major", "major")):
        etree.SubElement(st, q(tag)).text = str(student.get(key, "")).strip()
    sm = etree.SubElement(root, q("Semester"))
    etree.SubElement(sm, q("SemesterId")).text = semester["id"]
    etree.SubElement(sm, q("SemesterName")).text = semester["name"]
    cs = etree.SubElement(root, q("Courses"))
    for code in codes:
        name, credits, price = CATALOG[code]
        c = etree.SubElement(cs, q("Course"))
        etree.SubElement(c, q("CourseId")).text = code
        etree.SubElement(c, q("CourseName")).text = name
        etree.SubElement(c, q("Credits")).text = str(credits)
        etree.SubElement(c, q("TuitionPerCredit")).text = price
    etree.indent(root, space="  ")
    return reg_id, '<?xml version="1.0" encoding="UTF-8"?>\n' + etree.tostring(root, encoding="unicode") + "\n"


# --------------------------------------------------------------------------
# Kiểm thử hàng loạt
# --------------------------------------------------------------------------
def list_samples():
    out = []
    for key, rel, label in GROUPS:
        for p in sorted((ROOT / rel).glob("*.xml")):
            out.append({"group": key, "label": label, "name": p.name, "path": p.relative_to(ROOT).as_posix()})
    return out


def judge(group, res):
    failed = next((s["id"] for s in res["steps"] if s["status"] == "fail"), None)
    if group == "valid":
        return res["ok"], failed, "Pipeline chạy hết, không lỗi"
    if group == "invalid":
        return failed in ("parse", "xsd_a"), failed, "Bị từ chối ở Parse hoặc Academic XSD"
    return failed == "rules", failed, "Qua XSD nhưng bị chặn ở quy tắc nghiệp vụ"


def run_batch(save=True):
    rows = []
    if save:
        (OUTPUT / "finance").mkdir(parents=True, exist_ok=True)
    for s in list_samples():
        res = run_pipeline((ROOT / s["path"]).read_bytes(), strict=True)
        ok, failed, expect = judge(s["group"], res)
        first = next((e for st in res["steps"] for e in st["errors"] if st["status"] == "fail"), None)
        fin_name = None
        if save and res["finance_xml"] and res["ok"]:
            fin_name = "output/finance/%s.finance.xml" % Path(s["name"]).stem
            (ROOT / fin_name).write_text(res["finance_xml"], encoding="utf-8")
        rows.append({**s, "expected": expect, "failed_step": failed, "verdict": ok,
                     "statuses": {st["id"]: st["status"] for st in res["steps"]},
                     "steps": res["steps"], "invoice": res["invoice"], "finance_file": fin_name})
    summary = {"total": len(rows), "as_expected": sum(r["verdict"] for r in rows),
               "generated_at": stamp(), "rows": rows}
    if save:
        OUTPUT.mkdir(exist_ok=True)
        (OUTPUT / "validation_results.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
        (OUTPUT / "validation_results.txt").write_text(batch_text(summary), encoding="utf-8")
    return summary


def batch_text(summary):
    L = ["KẾT QUẢ KIỂM THỬ – Academic ⇄ Finance XML Lab", "Thời điểm chạy: " + summary["generated_at"],
         "Đúng kỳ vọng: %d/%d tài liệu" % (summary["as_expected"], summary["total"]), ""]
    mark = {"pass": "PASS", "fail": "FAIL", "warn": "WARN", "skip": "SKIP"}
    for r in summary["rows"]:
        L.append("=" * 78)
        L.append("[%s] %s" % (r["label"], r["path"]))
        L.append("Kỳ vọng: %s  →  %s" % (r["expected"], "ĐÚNG KỲ VỌNG" if r["verdict"] else "SAI KỲ VỌNG"))
        for i, st in enumerate(r["steps"], 1):
            L.append("  %d. %-20s %-4s  %s" % (i, st["name"], mark[st["status"]], st["message"]))
            for e in st["errors"]:
                loc = "dòng %s: " % e["line"] if e["line"] else ""
                L.append("       - %s%s" % (loc, e["message"]))
                if e["hint"]:
                    L.append("         → %s" % e["hint"])
            for rl in st["rules"]:
                L.append("       - %s %s %s – %s" % (rl["id"], mark[rl["status"]], rl["title"], rl["detail"]))
        if r["finance_file"]:
            L.append("  Finance XML: " + r["finance_file"])
        L.append("")
    return "\n".join(L)


# --------------------------------------------------------------------------
# HTTP server
# --------------------------------------------------------------------------
def safe_path(rel, base):
    p = (ROOT / rel).resolve()
    if base.resolve() not in p.parents or p.suffix.lower() not in (".xml", ".json", ".txt"):
        raise ValueError("Đường dẫn không hợp lệ")
    return p


class Handler(BaseHTTPRequestHandler):
    server_version = "XMLLab/1.0"

    def log_message(self, fmt, *args):
        pass

    def send(self, code, body, ctype="application/json; charset=utf-8"):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def json(self, obj, code=200):
        self.send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"))

    def host_ok(self):
        host = (self.headers.get("Host") or "").split(":")[0]
        return host in ("127.0.0.1", "localhost", "[::1]")

    def do_GET(self):
        if not self.host_ok():
            return self.json({"error": "Host không hợp lệ"}, 403)
        u = urlparse(self.path)
        qs = parse_qs(u.query)
        try:
            if u.path == "/":
                return self.send(200, INDEX_HTML.encode("utf-8"), "text/html; charset=utf-8")
            if u.path == "/api/files":
                return self.json({"items": list_samples(), "groups": [{"key": k, "label": l} for k, _, l in GROUPS]})
            if u.path == "/api/file":
                p = safe_path(qs["path"][0], DATA)
                return self.json({"text": p.read_text(encoding="utf-8"), "path": p.relative_to(ROOT).as_posix()})
            if u.path.startswith("/api/source/"):
                name = u.path.rsplit("/", 1)[1]
                if name not in SOURCES:
                    return self.json({"error": "Không có tệp"}, 404)
                return self.json({"text": SOURCES[name].read_text(encoding="utf-8")})
            if u.path == "/api/download":
                p = safe_path(qs["path"][0], OUTPUT)
                return self.send(200, p.read_bytes(), "application/octet-stream")
            if u.path == "/api/catalog":
                sx = etree.parse(str(XSD_ACADEMIC), parser())
                majors = sx.xpath("//xs:simpleType[@name='Major']//xs:enumeration/@value",
                                  namespaces={"xs": "http://www.w3.org/2001/XMLSchema"})
                return self.json({
                    "courses": [{"code": c, "name": v[0], "credits": v[1], "price": int(v[2])} for c, v in CATALOG.items()],
                    "semesters": [{"id": i, "name": n} for i, n in SEMESTERS],
                    "majors": list(majors), "maxCredits": MAX_CREDITS,
                    "students": [{"id": a, "name": b, "email": c, "major": d} for a, b, c, d in STUDENT_PRESETS]})
            return self.json({"error": "Không tìm thấy"}, 404)
        except (ValueError, KeyError, FileNotFoundError, IndexError) as ex:
            return self.json({"error": str(ex)}, 400)

    def do_POST(self):
        if not self.host_ok():
            return self.json({"error": "Host không hợp lệ"}, 403)
        if "application/json" not in (self.headers.get("Content-Type") or ""):
            return self.json({"error": "Cần Content-Type: application/json"}, 415)
        n = int(self.headers.get("Content-Length") or 0)
        if n > 2 * 1024 * 1024:
            return self.json({"error": "Tài liệu quá lớn (>2MB)"}, 413)
        try:
            body = json.loads(self.rfile.read(n) or b"{}")
            if self.path == "/api/run":
                return self.json(run_pipeline(str(body.get("xml", "")).encode("utf-8"), bool(body.get("strict", True))))
            if self.path == "/api/batch":
                return self.json(run_batch(save=True))
            if self.path == "/api/export":
                reg_id, xml = build_academic_xml(body["student"], body["semester"], body.get("status", "APPROVED"), body.get("courses", []))
                saved = None
                if body.get("save"):
                    EXPORTED.mkdir(parents=True, exist_ok=True)
                    saved = "data/exported/%s.xml" % reg_id
                    (ROOT / saved).write_text(xml, encoding="utf-8")
                return self.json({"xml": xml, "registrationId": reg_id, "saved": saved})
            return self.json({"error": "Không tìm thấy"}, 404)
        except (ValueError, KeyError, json.JSONDecodeError) as ex:
            return self.json({"error": "Yêu cầu không hợp lệ: %s" % ex}, 400)
        except Exception as ex:  # noqa
            return self.json({"error": "Lỗi máy chủ: %s" % ex}, 500)


def serve(port, open_browser):
    srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    url = "http://127.0.0.1:%d" % port
    print("Academic ⇄ Finance · XML Lab đang chạy tại %s  (Ctrl+C để dừng)" % url)
    if open_browser:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\nĐã dừng.")


def cli_check(path):
    res = run_pipeline(Path(path).read_bytes())
    mark = {"pass": "✓ PASS", "fail": "✕ FAIL", "warn": "! WARN", "skip": "– SKIP"}
    print(path)
    for i, st in enumerate(res["steps"], 1):
        print("  %d. %-18s %s  %s" % (i, st["name"], mark[st["status"]], st["message"]))
        for e in st["errors"]:
            print("       dòng %s: %s" % (e["line"], e["message"]))
        for r in st["rules"]:
            if r["status"] == "fail":
                print("       %s: %s" % (r["id"], r["detail"]))
    if res["finance_xml"] and res["ok"]:
        print("\n" + res["finance_xml"])
    return 0 if res["ok"] else 1


def main():
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8")
        except Exception:  # noqa
            pass
    ap = argparse.ArgumentParser(description="Academic ⇄ Finance XML Lab")
    ap.add_argument("--port", type=int, default=8013)
    ap.add_argument("--no-browser", action="store_true")
    ap.add_argument("--batch", action="store_true", help="chạy toàn bộ XML mẫu và ghi output/")
    ap.add_argument("--check", metavar="FILE", help="chạy pipeline cho một tệp XML")
    ap.add_argument("--export", metavar="MSV", help="in Academic XML mẫu của một sinh viên mẫu")
    a = ap.parse_args()
    if a.check:
        sys.exit(cli_check(a.check))
    if a.export:
        st = next((s for s in STUDENT_PRESETS if s[0] == a.export), None)
        if not st:
            sys.exit("MSV mẫu: " + ", ".join(s[0] for s in STUDENT_PRESETS))
        _, xml = build_academic_xml({"id": st[0], "name": st[1], "email": st[2], "major": st[3]},
                                    {"id": SEMESTERS[0][0], "name": SEMESTERS[0][1]}, "APPROVED",
                                    ["INT1448", "INT1434", "INT1313"], reg_id="REG202608250001")
        print(xml)
        return
    if a.batch:
        s = run_batch(save=True)
        print(batch_text(s))
        print("Đã ghi: output/validation_results.json, output/validation_results.txt, output/finance/*.finance.xml")
        sys.exit(0 if s["as_expected"] == s["total"] else 1)
    serve(a.port, not a.no_browser)


INDEX_HTML = r'''<!doctype html>
<html lang="vi">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Academic ⇄ Finance · XML Lab</title>
<style>
:root{
  --paper:#f3efe6;--card:#fffdf8;--ink:#1d2433;--ink2:#4a5365;--mute:#8a8576;--line:#e0d9c8;--line2:#cfc6af;
  --acad:#b4531a;--acad-bg:#fbeadc;--acad-ln:#ecc7a8;
  --fin:#0e6a62;--fin-bg:#dff0ec;--fin-ln:#a9d3cb;
  --ok:#2b7a4b;--ok-bg:#e3f3e8;--bad:#b3261e;--bad-bg:#fbe5e2;--warn:#9a6700;--warn-bg:#fdf1d3;
  --serif:"Iowan Old Style","Palatino Linotype",Palatino,"Noto Serif","Source Serif Pro",Georgia,serif;
  --sans:"Segoe UI",system-ui,-apple-system,"Helvetica Neue",Arial,sans-serif;
  --mono:"Cascadia Code","JetBrains Mono","SF Mono",ui-monospace,Consolas,Menlo,monospace;
  --lh:20px;
}
*{box-sizing:border-box}
html,body{margin:0}
body{font-family:var(--sans);color:var(--ink);background-color:var(--paper);font-size:14px;line-height:1.45;
  background-image:linear-gradient(rgba(29,36,51,.045) 1px,transparent 1px),linear-gradient(90deg,rgba(29,36,51,.045) 1px,transparent 1px);
  background-size:28px 28px;min-height:100vh}
button{font:inherit;cursor:pointer}
h1,h2,h3,h4{margin:0}
.top{display:flex;align-items:center;gap:24px;padding:14px 28px;border-bottom:1px solid var(--line2);background:rgba(255,253,248,.92);backdrop-filter:blur(6px);position:sticky;top:0;z-index:20}
.brand{display:flex;align-items:center;gap:12px}
.brand svg{flex:none}
.kicker{font-size:10.5px;letter-spacing:.14em;color:var(--mute);font-weight:600}
.brand h1{font-family:var(--serif);font-size:24px;font-weight:700;letter-spacing:-.01em;line-height:1.1}
.brand h1 .a{color:var(--acad)}.brand h1 .f{color:var(--fin)}.brand h1 .sw{color:var(--mute);font-weight:400;margin:0 2px}
nav{display:flex;gap:4px;margin-left:12px;background:#ece6d6;padding:4px;border-radius:999px}
nav button{border:0;background:transparent;padding:7px 16px;border-radius:999px;color:var(--ink2);font-weight:600;font-size:13px}
nav button:hover{color:var(--ink)}
nav button.on{background:var(--ink);color:#fff}
.who{margin-left:auto;text-align:right;line-height:1.2}
.who b{font-family:var(--serif);font-size:15px}.who span{font-family:var(--mono);font-size:12px;color:var(--mute)}
main{padding:18px 28px 40px;max-width:1720px;margin:0 auto}
.tab[hidden]{display:none}

/* ---- pipeline strip ---- */
.strip{display:grid;grid-template-columns:3fr 1fr 2fr;gap:30px;margin-bottom:16px}
.grp{position:relative;border-radius:14px;padding:26px 10px 10px;border:1px solid}
.grp>h4{position:absolute;top:7px;left:14px;font-size:10px;letter-spacing:.16em;font-weight:700}
.grp+.grp::before{content:"";position:absolute;left:-30px;top:50%;width:30px;border-top:2px dashed var(--line2)}
.grp+.grp::after{content:"▸";position:absolute;left:-14px;top:calc(50% - 11px);color:var(--mute);font-size:16px}
.g-a{background:var(--acad-bg);border-color:var(--acad-ln)}.g-a>h4{color:var(--acad)}
.g-x{background:#ece8f6;border-color:#cfc6e6}.g-x>h4{color:#5b4b9a}
.g-f{background:var(--fin-bg);border-color:var(--fin-ln)}.g-f>h4{color:var(--fin)}
.nodes{display:flex;gap:8px}
.node{flex:1;min-width:0;background:var(--card);border:1.5px solid var(--line2);border-radius:10px;padding:8px 10px;display:flex;gap:9px;align-items:flex-start;text-align:left;color:var(--ink)}
.node .ic{flex:none;width:22px;height:22px;border-radius:50%;display:grid;place-items:center;font-size:12px;font-weight:700;background:#ebe5d4;color:var(--mute);margin-top:1px}
.node b{display:block;font-size:13px;line-height:1.2}
.node small{display:block;color:var(--mute);font-size:11px;line-height:1.25;margin-top:2px}
.node.st-pass{border-color:var(--ok)}.node.st-pass .ic{background:var(--ok);color:#fff}
.node.st-fail{border-color:var(--bad);background:#fff6f5}.node.st-fail .ic{background:var(--bad);color:#fff}
.node.st-warn{border-color:var(--warn)}.node.st-warn .ic{background:var(--warn);color:#fff}
.node.st-skip{opacity:.55;border-style:dashed}
.node:hover{box-shadow:0 2px 0 rgba(29,36,51,.12)}

/* ---- panels ---- */
.grid3{display:grid;grid-template-columns:250px minmax(0,1.1fr) minmax(0,1fr);gap:14px;align-items:start}
.panel{background:var(--card);border:1px solid var(--line2);border-radius:14px;overflow:hidden;box-shadow:0 1px 0 rgba(29,36,51,.06);display:flex;flex-direction:column;height:calc(100vh - 262px);min-height:520px}
.panel>h3{font-family:var(--serif);font-size:15px;padding:12px 14px 8px}
.ptabs{display:flex;gap:2px;padding:8px 8px 0;border-bottom:1px solid var(--line);background:#f7f3e8;flex:none;overflow-x:auto}
.ptabs button{border:0;background:transparent;padding:8px 12px;font-size:12.5px;font-weight:600;color:var(--ink2);border-bottom:2.5px solid transparent;white-space:nowrap;font-family:inherit}
.ptabs button.on{color:var(--ink);border-bottom-color:var(--ink)}
.ptabs button.m{font-family:var(--mono);font-weight:500;font-size:12px}
.lib{overflow:auto}
.lib h4{font-size:10.5px;letter-spacing:.12em;color:var(--mute);padding:10px 14px 4px;text-transform:uppercase;display:flex;justify-content:space-between}
.lib button.it{display:flex;align-items:center;gap:8px;width:100%;text-align:left;border:0;background:transparent;padding:6px 14px;font-size:12.5px;color:var(--ink);border-left:3px solid transparent}
.lib button.it:hover{background:#f6f1e3}
.lib button.it.on{background:#f1ead6;border-left-color:var(--ink);font-weight:600}
.lib .dot{flex:none;width:9px;height:9px;border-radius:50%}
.lib .d-valid{background:var(--ok)}.lib .d-invalid{background:var(--bad)}.lib .d-rules{background:var(--warn)}
.lib .nm{overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-family:var(--mono);font-size:11.5px}
.lib .newb{margin:12px 14px;border:1.5px dashed var(--line2);background:transparent;border-radius:8px;padding:7px;width:calc(100% - 28px);color:var(--ink2);font-weight:600}
.edwrap{position:relative;flex:1;display:flex;min-height:0;background:#fffefb}
.gut{margin:0;padding:12px 8px 12px 0;width:46px;text-align:right;font:12px/var(--lh) var(--mono);color:#aaa392;background:#f7f3e8;border-right:1px solid var(--line);overflow:hidden;user-select:none;flex:none}
.gut span.bad{color:#fff;background:var(--bad);display:inline-block;min-width:26px;border-radius:3px 0 0 3px;padding-right:3px}
#ta{flex:1;border:0;outline:0;resize:none;padding:12px 14px;font:13px/var(--lh) var(--mono);color:var(--ink);background:transparent;white-space:pre;overflow:auto;tab-size:2}
.codeview{flex:1;overflow:auto;font:12.5px/var(--lh) var(--mono);padding:10px 0;background:#fffefb;min-height:0}
.codeview .ln{display:flex;min-width:max-content}
.codeview .ln i{flex:none;width:46px;text-align:right;padding-right:12px;color:#aaa392;font-style:normal;user-select:none}
.codeview .ln code{white-space:pre;font:inherit;padding-right:20px}
.codeview .ln.bad{background:var(--bad-bg)}
.codeview.empty{display:grid;place-items:center;color:var(--mute);font-family:var(--sans)}
.tg{color:#0b5f8a}.at{color:#9a4d00}.av{color:#2b7a4b}.cm{color:#8a8576;font-style:italic}.pi{color:#7b5ea7}
.bar{display:flex;align-items:center;gap:14px;padding:9px 12px;border-top:1px solid var(--line);background:#f7f3e8;flex:none;flex-wrap:wrap}
.bar label{font-size:12px;color:var(--ink2);display:flex;gap:6px;align-items:center}
.bar .pos{font:11.5px var(--mono);color:var(--mute);margin-left:auto}
.primary{border:0;background:var(--ink);color:#fff;padding:8px 16px;border-radius:8px;font-weight:700;letter-spacing:.01em}
.primary:hover{background:#2c3650}.primary:disabled{opacity:.5}
.ghost{border:1.5px solid var(--line2);background:var(--card);padding:6px 12px;border-radius:8px;font-weight:600;color:var(--ink2);font-size:12.5px}
.ghost:hover{border-color:var(--ink);color:var(--ink)}
.resbody{flex:1;overflow:auto;padding:12px;min-height:0}
.empty{color:var(--mute);text-align:center;padding:40px 10px}

/* ---- step cards ---- */
.step{border:1px solid var(--line2);border-left-width:5px;border-radius:10px;margin-bottom:10px;background:var(--card);scroll-margin-top:8px}
.step.st-pass{border-left-color:var(--ok)}.step.st-fail{border-left-color:var(--bad)}.step.st-warn{border-left-color:var(--warn)}.step.st-skip{border-left-color:var(--line2);opacity:.65}
.sh{display:flex;align-items:center;gap:10px;padding:9px 12px}
.sh .ic{flex:none;width:22px;height:22px;border-radius:50%;display:grid;place-items:center;font-size:12px;font-weight:700;color:#fff;background:var(--mute)}
.st-pass .sh .ic{background:var(--ok)}.st-fail .sh .ic{background:var(--bad)}.st-warn .sh .ic{background:var(--warn)}
.sh b{font-size:13px}.sh small{display:block;color:var(--mute);font-size:11.5px}
.sh .ms{margin-left:auto;font:11px var(--mono);color:var(--mute)}
.sb{padding:0 12px 11px 44px;font-size:12.5px}
.sb p{margin:0 0 6px;color:var(--ink2)}
.errs{list-style:none;margin:0;padding:0}
.errs li{padding:7px 9px;border-radius:8px;background:var(--bad-bg);margin-bottom:6px;display:grid;grid-template-columns:auto 1fr;gap:3px 10px;cursor:pointer}
.errs li:hover{outline:1.5px solid var(--bad)}
.errs .lnno{font:600 11px var(--mono);color:#fff;background:var(--bad);border-radius:4px;padding:1px 6px;height:max-content;margin-top:1px}
.errs .em{font:12px/1.4 var(--mono);color:#6a1912;word-break:break-word}
.errs .hint{grid-column:2;color:var(--ink2);font-size:12px}
.errs .hint::before{content:"→ ";color:var(--bad)}
table.rt{width:100%;border-collapse:collapse;font-size:12.5px}
.rt td{padding:6px 6px;border-top:1px solid var(--line);vertical-align:top}
.rt td:first-child{width:58px;font:600 11.5px var(--mono)}
.chip{display:inline-block;padding:1px 8px;border-radius:999px;font-size:11px;font-weight:700}
.chip.pass{background:var(--ok-bg);color:var(--ok)}.chip.fail{background:var(--bad-bg);color:var(--bad)}.chip.warn{background:var(--warn-bg);color:var(--warn)}.chip.skip{background:#ece6d6;color:var(--mute)}
.rt .d{color:var(--ink2);font-size:12px;margin-top:2px}
.rt tr.fail td{background:#fff4f3}

/* ---- invoice ---- */
.inv{border:1px solid var(--fin-ln);border-radius:12px;overflow:hidden;background:#fff}
.inv header{background:var(--fin);color:#fff;padding:14px 18px;display:flex;justify-content:space-between;gap:14px;align-items:flex-start}
.inv header h3{font-family:var(--serif);font-size:20px}
.inv header small{opacity:.8;font-size:11px;letter-spacing:.1em}
.inv header .id{font:600 12px var(--mono);text-align:right}
.inv .meta{display:grid;grid-template-columns:1fr 1fr;gap:12px;padding:14px 18px;border-bottom:1px solid var(--line)}
.inv .meta small{display:block;color:var(--mute);font-size:10.5px;letter-spacing:.1em;text-transform:uppercase}
.inv table{width:100%;border-collapse:collapse;font-size:12.5px}
.inv th{font-size:10.5px;letter-spacing:.08em;text-transform:uppercase;color:var(--mute);text-align:left;padding:8px 10px;background:#f7faf9}
.inv td{padding:7px 10px;border-top:1px solid #eef2f0}
.inv .r{text-align:right;font-variant-numeric:tabular-nums}
.inv .code{font-family:var(--mono);font-size:11.5px}
.inv tfoot td{border-top:2px solid var(--fin);font-weight:700;background:#f7faf9}
.inv .stat{margin:12px 18px 16px;display:flex;justify-content:space-between;align-items:center}
.stamp{border:2px solid var(--acad);color:var(--acad);font:800 13px var(--mono);letter-spacing:.14em;padding:3px 12px;border-radius:6px;transform:rotate(-3deg)}

/* ---- mapping ---- */
table.map{width:100%;border-collapse:collapse;font-size:12px}
.map th{font-size:10.5px;letter-spacing:.1em;text-transform:uppercase;color:var(--mute);text-align:left;padding:6px 8px}
.map td{padding:6px 8px;border-top:1px solid var(--line);vertical-align:top}
.map td:nth-child(1){font-family:var(--mono);color:var(--acad);font-size:11.5px}
.map td:nth-child(2){font-family:var(--mono);color:var(--fin);font-size:11.5px}
.kind{font-size:10px;font-weight:700;letter-spacing:.05em;padding:1px 7px;border-radius:4px;background:#ece6d6;color:var(--ink2);white-space:nowrap;display:inline-block;margin-bottom:2px}
.kind.compute{background:#e5def7;color:#4a3a8a}.kind.format{background:#dcecf7;color:#115b86}.kind.const{background:#f3ead1;color:#7a5800}.kind.drop{background:var(--bad-bg);color:var(--bad)}.kind.attr{background:var(--acad-bg);color:var(--acad)}

/* ---- other tabs ---- */
.page{background:var(--card);border:1px solid var(--line2);border-radius:14px;padding:22px 24px}
.page h2{font-family:var(--serif);font-size:22px;margin-bottom:4px}
.page .lead{color:var(--ink2);margin:0 0 18px;max-width:84ch}
.exgrid{display:grid;grid-template-columns:minmax(300px,380px) minmax(0,1fr);gap:22px}
.fld{margin-bottom:11px}.fld>label{display:block;font-size:11px;letter-spacing:.08em;text-transform:uppercase;color:var(--mute);font-weight:700;margin-bottom:3px}
.fld input,.fld select{width:100%;padding:8px 10px;border:1.5px solid var(--line2);border-radius:8px;font:inherit;background:#fff;color:var(--ink)}
.fld input:focus,.fld select:focus{outline:0;border-color:var(--acad)}
.crs{display:grid;grid-template-columns:repeat(auto-fill,minmax(250px,1fr));gap:8px}
.cr{display:flex;gap:10px;align-items:flex-start;border:1.5px solid var(--line2);border-radius:10px;padding:9px 11px;cursor:pointer;background:#fff}
.cr:hover{border-color:var(--ink2)}.cr.on{border-color:var(--acad);background:var(--acad-bg)}
.fld .cr input{width:auto;padding:0;margin-top:3px;accent-color:var(--acad);flex:none}
.cr b{display:block;font-size:13px}.cr small{color:var(--mute);font-size:11.5px}.cr .cd{font:600 11px var(--mono);color:var(--acad)}
.meter{margin:14px 0;padding:12px 14px;border:1px solid var(--line2);border-radius:10px;background:#fff}
.meter .row{display:flex;justify-content:space-between;font-size:13px;margin-bottom:6px}
.meter .tr{height:10px;border-radius:6px;background:#ece6d6;overflow:hidden}
.meter .fl{height:100%;background:var(--acad);transition:width .2s}
.meter.over .fl{background:var(--bad)}.meter p{margin:6px 0 0;font-size:12px;color:var(--ink2)}
.meter.over p{color:var(--bad);font-weight:600}
.actions{display:flex;gap:8px;flex-wrap:wrap;margin:12px 0}
.pv{height:360px;border:1px solid var(--line2);border-radius:10px;display:flex;flex-direction:column;overflow:hidden}
.tiles{display:grid;grid-template-columns:repeat(4,1fr);gap:12px;margin:14px 0}
.tile{border:1px solid var(--line2);border-radius:12px;padding:12px 14px;background:#fff}
.tile small{display:block;color:var(--mute);font-size:10.5px;letter-spacing:.1em;text-transform:uppercase}
.tile b{font-family:var(--serif);font-size:26px}
table.bt{width:100%;border-collapse:collapse;font-size:12.5px}
.bt th{font-size:10.5px;letter-spacing:.08em;text-transform:uppercase;color:var(--mute);text-align:left;padding:8px 8px;border-bottom:2px solid var(--ink)}
.bt td{padding:7px 8px;border-bottom:1px solid var(--line);vertical-align:middle}
.bt tr.row{cursor:pointer}.bt tr.row:hover td{background:#f8f3e5}
.bt .f{font-family:var(--mono);font-size:11.5px}
.pill{display:inline-grid;place-items:center;width:26px;height:22px;border-radius:6px;font-weight:700;font-size:12px}
.pill.pass{background:var(--ok-bg);color:var(--ok)}.pill.fail{background:var(--bad);color:#fff}.pill.warn{background:var(--warn-bg);color:var(--warn)}.pill.skip{background:#ece6d6;color:#b5ad98}
.two{display:grid;grid-template-columns:1fr 1fr;gap:18px;margin-bottom:20px}
.box{border:1px solid var(--line2);border-radius:12px;padding:14px 16px;background:#fff}
.box h3{font-family:var(--serif);font-size:16px;margin-bottom:8px}
.box.can{border-top:4px solid var(--ok)}.box.cant{border-top:4px solid var(--bad)}
.box ul{margin:0;padding-left:18px;color:var(--ink2)}.box li{margin:3px 0}
.lim td:first-child{font:700 12px var(--mono);white-space:nowrap}
.tag{font-size:10.5px;font-weight:700;padding:2px 8px;border-radius:999px}
.tag.impl{background:var(--ok-bg);color:var(--ok)}.tag.no{background:#ece6d6;color:var(--ink2)}
.toast{position:fixed;bottom:22px;left:50%;transform:translateX(-50%);background:var(--ink);color:#fff;padding:10px 18px;border-radius:10px;z-index:50;font-size:13px}
@media(max-width:1180px){
  .grid3{grid-template-columns:1fr}.panel{height:auto;min-height:420px}.lib{max-height:260px}.strip{grid-template-columns:1fr;gap:26px}
  .grp+.grp::before,.grp+.grp::after{display:none}.exgrid,.two{grid-template-columns:1fr}.tiles{grid-template-columns:1fr 1fr}
  .top{flex-wrap:wrap;gap:10px}.who{display:none}.nodes{flex-wrap:wrap}.node{flex:1 1 140px}
}
</style>
</head>
<body>
<header class="top">
  <div class="brand">
    <svg width="38" height="38" viewBox="0 0 38 38" aria-hidden="true"><rect x="1" y="1" width="36" height="36" rx="9" fill="#fffdf8" stroke="#cfc6af" stroke-width="1.5"/><path d="M15 11 8 19l7 8" fill="none" stroke="#b4531a" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"/><path d="m23 11 7 8-7 8" fill="none" stroke="#0e6a62" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"/></svg>
    <div><div class="kicker">CHỦ ĐỀ 13 · XML · XSD · XSLT</div><h1><span class="a">Academic</span><span class="sw">⇄</span><span class="f">Finance</span></h1></div>
  </div>
  <nav id="nav">
    <button data-tab="pipe" class="on">Pipeline</button>
    <button data-tab="export">Xuất đăng ký</button>
    <button data-tab="batch">Kiểm thử hàng loạt</button>
    <button data-tab="limits">Giới hạn của XSD</button>
  </nav>
  <div class="who"><b>Trần Văn Hoàng</b><br><span>B24DCCC130 · PTIT</span></div>
</header>

<main>
<!-- ================= PIPELINE ================= -->
<section class="tab" id="tab-pipe">
  <div class="strip" id="strip"></div>
  <div class="grid3">
    <aside class="panel">
      <h3>Thư viện tài liệu</h3>
      <div class="lib" id="lib"></div>
    </aside>

    <section class="panel">
      <div class="ptabs" id="edtabs">
        <button data-v="xml" class="on">Academic XML</button>
        <button data-v="academic.xsd" class="m">academic.xsd</button>
        <button data-v="finance.xsd" class="m">finance.xsd</button>
        <button data-v="academic_to_finance.xslt" class="m">academic_to_finance.xslt</button>
      </div>
      <div class="edwrap" id="edwrap"><pre class="gut" id="gut"></pre><textarea id="ta" spellcheck="false" wrap="off"></textarea></div>
      <div class="codeview" id="srcview" hidden></div>
      <div class="bar">
        <button class="primary" id="btnRun">Chạy pipeline ▶</button>
        <label title="Bật: vi phạm quy tắc nghiệp vụ sẽ dừng trước XSLT"><input type="checkbox" id="strict" checked> Chặn khi vi phạm quy tắc nghiệp vụ</label>
        <span class="pos" id="pos">Ctrl+Enter để chạy</span>
      </div>
    </section>

    <section class="panel">
      <div class="ptabs" id="restabs">
        <button data-v="result" class="on">Kết quả</button>
        <button data-v="finance">Finance XML</button>
        <button data-v="invoice">Hóa đơn</button>
        <button data-v="map">Ánh xạ trường</button>
      </div>
      <div class="resbody" id="resbody"></div>
    </section>
  </div>
</section>

<!-- ================= EXPORT ================= -->
<section class="tab" id="tab-export" hidden>
  <div class="page">
    <h2>Ứng dụng Academic – xuất thông tin đăng ký học phần ra XML</h2>
    <p class="lead">Chọn sinh viên, học kỳ và các học phần trong danh mục; ứng dụng dựng tài liệu <code>AcademicRegistration</code> bằng XML Parser (lxml) nên ký tự đặc biệt được escape đúng. Có thể sửa tay các ô thông tin sinh viên để thử tạo dữ liệu sai rồi đưa vào Pipeline.</p>
    <div class="exgrid">
      <div>
        <div class="fld"><label>Chọn nhanh sinh viên</label><select id="exPreset"></select></div>
        <div class="fld"><label>Mã sinh viên</label><input id="exId"></div>
        <div class="fld"><label>Họ và tên</label><input id="exName"></div>
        <div class="fld"><label>Email</label><input id="exEmail"></div>
        <div class="fld"><label>Ngành</label><select id="exMajor"></select></div>
        <div class="fld"><label>Học kỳ</label><select id="exSem"></select></div>
        <div class="fld"><label>Trạng thái đăng ký</label><select id="exStatus"><option>APPROVED</option><option>PENDING</option><option>REJECTED</option></select></div>
      </div>
      <div>
        <div class="fld"><label>Học phần (danh mục mẫu)</label><div class="crs" id="exCourses"></div></div>
        <div class="meter" id="exMeter"><div class="row"><span id="exCredits"></span><span id="exAmount"></span></div><div class="tr"><div class="fl" id="exFill"></div></div><p id="exNote"></p></div>
        <div class="actions">
          <button class="primary" id="exGen">Tạo Academic XML</button>
          <button class="ghost" id="exOpen" disabled>Đưa vào Pipeline →</button>
          <button class="ghost" id="exSave" disabled>Lưu vào data/exported/</button>
          <span id="exMsg" style="align-self:center;color:var(--ink2);font-size:12.5px"></span>
        </div>
        <div class="pv"><div class="codeview empty" id="exPv">Chưa có XML – nhấn «Tạo Academic XML».</div></div>
      </div>
    </div>
  </div>
</section>

<!-- ================= BATCH ================= -->
<section class="tab" id="tab-batch" hidden>
  <div class="page">
    <h2>Kiểm thử hàng loạt</h2>
    <p class="lead">Chạy toàn bộ tài liệu mẫu qua pipeline: 5 XML hợp lệ, 6 XML không hợp lệ và 4 XML hợp lệ theo XSD nhưng vi phạm quy tắc nghiệp vụ. Kết quả được ghi vào <code>output/validation_results.json</code>, <code>.txt</code> và các tệp Finance XML trong <code>output/finance/</code>.</p>
    <div class="actions"><button class="primary" id="btnBatch">Chạy 15 tài liệu</button><span id="batchMsg" style="align-self:center;font-size:12.5px;color:var(--ink2)"></span></div>
    <div id="batchOut"></div>
  </div>
</section>

<!-- ================= LIMITS ================= -->
<section class="tab" id="tab-limits" hidden>
  <div class="page" id="limitsPage"></div>
</section>
</main>

<script>
const $=s=>document.querySelector(s), $$=s=>[...document.querySelectorAll(s)];
const esc=s=>String(s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;');
const money=n=>Number(n).toLocaleString('vi-VN');
const api=async(url,body)=>{
  const r=await fetch(url,body!==undefined?{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}:{});
  const j=await r.json(); if(!r.ok) throw new Error(j.error||r.statusText); return j;
};
const toast=m=>{const t=document.createElement('div');t.className='toast';t.textContent=m;document.body.appendChild(t);setTimeout(()=>t.remove(),3200)};
const LH=20;
const IC={pass:'✓',fail:'✕',warn:'!',skip:'–',idle:'○'};
const STEPS=[['parse','Parse XML','Well-formed','a'],['xsd_a','Academic XSD','Cấu trúc · kiểu · ràng buộc','a'],['rules','Nghiệp vụ','Ngoài khả năng XSD','a'],
  ['xslt','XSLT','Academic → Finance','x'],['xsd_f','Finance XSD','Kiểm tra đầu ra','f'],['recon','Đối soát','Σ Amount = Total','f']];
const state={tab:'pipe',files:[],cur:null,result:null,edv:'xml',resv:'result',src:{},cat:null,errLines:new Set(),exOut:null};

/* ---------- highlight ---------- */
function esc2(s){return s.replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;')}
function hlTags(s){
  if(!s) return '';
  let h=esc2(s);
  h=h.replace(/(&lt;\?[\s\S]*?\?&gt;)/g,'<span class="pi">$1</span>');
  h=h.replace(/(&lt;\/?)([A-Za-z_][\w:.-]*)((?:\s+[\w:.-]+\s*=\s*(?:"[^"]*"|'[^']*'))*)\s*(\/?&gt;)/g,(m,a,b,c,d)=>{
    c=c.replace(/([\w:.-]+)(\s*=\s*)("[^"]*"|'[^']*')/g,'<span class="at">$1</span>$2<span class="av">$3</span>');
    return '<span class="tg">'+a+b+'</span>'+c+'<span class="tg">'+d+'</span>';
  });
  return h;
}
function hlLine(s){return s.split(/(<!--.*?-->)/).map((p,i)=>i%2?'<span class="cm">'+esc2(p)+'</span>':hlTags(p)).join('')}
function codeView(text,errs){
  return text.replace(/\r\n/g,'\n').split('\n').map((l,i)=>'<div class="ln'+(errs&&errs.has(i+1)?' bad':'')+'"><i>'+(i+1)+'</i><code>'+(hlLine(l)||' ')+'</code></div>').join('');
}

/* ---------- tabs ---------- */
function showTab(t){
  state.tab=t;
  $$('#nav button').forEach(b=>b.classList.toggle('on',b.dataset.tab===t));
  $$('.tab').forEach(s=>s.hidden=s.id!=='tab-'+t);
}
$('#nav').addEventListener('click',e=>{const b=e.target.closest('button');if(b)showTab(b.dataset.tab)});

/* ---------- strip ---------- */
function renderStrip(){
  const st=state.result?Object.fromEntries(state.result.steps.map(s=>[s.id,s])):{};
  const grp={a:['ACADEMIC','g-a'],x:['CẦU NỐI','g-x'],f:['FINANCE','g-f']};
  $('#strip').innerHTML=['a','x','f'].map(g=>'<div class="grp '+grp[g][1]+'"><h4>'+grp[g][0]+'</h4><div class="nodes">'+
    STEPS.map((s,i)=>[s,i]).filter(([s])=>s[3]===g).map(([s,i])=>{
      const status=st[s[0]]?st[s[0]].status:'idle';
      return '<button class="node st-'+status+'" data-step="'+s[0]+'"><span class="ic">'+IC[status]+'</span><span><b>'+(i+1)+' · '+s[1]+'</b><small>'+s[2]+'</small></span></button>';
    }).join('')+'</div></div>').join('');
}
$('#strip').addEventListener('click',e=>{
  const n=e.target.closest('.node');if(!n)return;
  setRes('result');const c=document.getElementById('step-'+n.dataset.step);if(c)c.scrollIntoView({behavior:'smooth',block:'start'});
});

/* ---------- library ---------- */
function buildLib(groups){
  const html=groups.map(g=>{
    const items=state.files.filter(f=>f.group===g.key);
    return '<h4><span>'+esc(g.label)+'</span><span>'+items.length+'</span></h4>'+items.map(f=>
      '<button class="it" data-path="'+f.path+'"><span class="dot d-'+g.key+'"></span><span class="nm" title="'+esc(f.name)+'">'+esc(f.name.replace(/\.xml$/,''))+'</span></button>').join('');
  }).join('')+'<button class="newb" id="btnNew">＋ Tài liệu trống</button>';
  $('#lib').innerHTML=html;
}
$('#lib').addEventListener('click',e=>{
  if(e.target.id==='btnNew'){state.cur=null;setEd('xml');ta.value='<?xml version="1.0" encoding="UTF-8"?>\n<a:AcademicRegistration xmlns:a="http://ptit.edu.vn/academic"\n    registrationId="REG202612060001" createdAt="2026-12-06T08:00:00+07:00" status="APPROVED">\n  \n</a:AcademicRegistration>\n';state.errLines=new Set();updateGutter();markLib();return}
  const b=e.target.closest('.it');if(b)openFile(b.dataset.path);
});
function markLib(){$$('#lib .it').forEach(b=>b.classList.toggle('on',b.dataset.path===state.cur))}
async function openFile(path){
  try{const j=await api('/api/file?path='+encodeURIComponent(path));state.cur=path;setEd('xml');ta.value=j.text;markLib();updateGutter();await run()}
  catch(e){toast(e.message)}
}

/* ---------- editor ---------- */
const ta=$('#ta'),gut=$('#gut');
function updateGutter(){
  const n=ta.value.split('\n').length;let h='';
  for(let i=1;i<=n;i++)h+='<span'+(state.errLines.has(i)?' class="bad"':'')+'>'+i+'</span>\n';
  gut.innerHTML=h;gut.scrollTop=ta.scrollTop;
}
ta.addEventListener('input',()=>{state.errLines=new Set();updateGutter()});
ta.addEventListener('scroll',()=>{gut.scrollTop=ta.scrollTop});
function pos(){const v=ta.value.slice(0,ta.selectionStart).split('\n');$('#pos').textContent='Dòng '+v.length+', cột '+(v[v.length-1].length+1)+' · Ctrl+Enter để chạy'}
['keyup','click'].forEach(ev=>ta.addEventListener(ev,pos));
ta.addEventListener('keydown',e=>{
  if((e.ctrlKey||e.metaKey)&&e.key==='Enter'){e.preventDefault();run()}
  if(e.key==='Tab'){e.preventDefault();const s=ta.selectionStart;ta.setRangeText('  ',s,ta.selectionEnd,'end');ta.dispatchEvent(new Event('input'))}
});
function setEd(v){
  state.edv=v;
  $$('#edtabs button').forEach(b=>b.classList.toggle('on',b.dataset.v===v));
  const isXml=v==='xml';
  $('#edwrap').hidden=!isXml;$('#srcview').hidden=isXml;
  if(!isXml){const t=state.src[v];$('#srcview').innerHTML=t?codeView(t):'Đang tải…'}
}
$('#edtabs').addEventListener('click',e=>{const b=e.target.closest('button');if(b)setEd(b.dataset.v)});
function jumpTo(line){
  setEd('xml');const L=ta.value.split('\n');let off=0;for(let i=0;i<line-1&&i<L.length;i++)off+=L[i].length+1;
  ta.focus();ta.setSelectionRange(off,off+(L[line-1]||'').length);ta.scrollTop=Math.max(0,(line-4)*LH);gut.scrollTop=ta.scrollTop;pos();
}

/* ---------- run ---------- */
async function run(){
  const b=$('#btnRun');b.disabled=true;b.textContent='Đang chạy…';
  try{state.result=await api('/api/run',{xml:ta.value,strict:$('#strict').checked})}catch(e){toast(e.message);b.disabled=false;b.textContent='Chạy pipeline ▶';return}
  b.disabled=false;b.textContent='Chạy pipeline ▶';
  const errs=new Set();
  state.result.steps.forEach(s=>{
    if(s.id==='parse'||s.id==='xsd_a')s.errors.forEach(e=>e.line&&errs.add(e.line));
    if(s.id==='rules')s.rules.forEach(r=>r.status==='fail'&&r.line&&errs.add(r.line));
  });
  state.errLines=errs;updateGutter();renderStrip();setRes(state.result.ok?'invoice':'result');
}
$('#btnRun').addEventListener('click',run);

/* ---------- results ---------- */
function setRes(v){
  state.resv=v;$$('#restabs button').forEach(b=>b.classList.toggle('on',b.dataset.v===v));renderRes();
}
$('#restabs').addEventListener('click',e=>{const b=e.target.closest('button');if(b)setRes(b.dataset.v)});
function stepCard(s,i){
  let body='<p>'+esc(s.message)+'</p>';
  if(s.errors.length&&s.status!=='skip'){
    body+='<ul class="errs">'+s.errors.map(e=>'<li data-line="'+(e.line||0)+'" data-src="'+s.id+'"><span class="lnno">'+(e.line?'Dòng '+e.line:'—')+'</span><span class="em">'+esc(e.message)+'</span>'+(e.hint?'<span class="hint">'+esc(e.hint)+'</span>':'')+'</li>').join('')+'</ul>';
  }
  if(s.rules.length){
    body+='<table class="rt">'+s.rules.map(r=>'<tr class="'+r.status+'"><td>'+r.id+'</td><td><span class="chip '+r.status+'">'+(r.status==='pass'?'ĐẠT':'VI PHẠM')+'</span> '+esc(r.title)+'<div class="d">'+esc(r.detail)+'</div></td></tr>').join('')+'</table>';
  }
  return '<div class="step st-'+s.status+'" id="step-'+s.id+'"><div class="sh"><span class="ic">'+IC[s.status]+'</span><div><b>'+(i+1)+' · '+esc(s.name)+'</b><small>'+esc(s.desc)+'</small></div>'+(s.status!=='skip'?'<span class="ms">'+s.ms+' ms</span>':'')+'</div><div class="sb">'+body+'</div></div>';
}
function renderRes(){
  const r=state.result,box=$('#resbody');
  if(!r){box.innerHTML='<div class="empty">Chọn một tài liệu trong thư viện hoặc nhấn «Chạy pipeline».</div>';return}
  if(state.resv==='result'){
    const bad=r.steps.find(s=>s.status==='fail');
    const head=r.ok?'<div class="step st-pass" style="padding:10px 14px"><b>Toàn bộ pipeline thành công</b> – tài liệu hợp lệ, đã chuyển sang Finance và đối soát khớp.</div>'
      :'<div class="step st-fail" style="padding:10px 14px"><b>Pipeline dừng ở bước «'+esc(bad?bad.name:'?')+'»</b> – các bước sau được bỏ qua.</div>';
    box.innerHTML=head+r.steps.map(stepCard).join('');
  }else if(state.resv==='finance'){
    if(!r.finance_xml){box.innerHTML='<div class="empty">Chưa có Finance XML vì pipeline dừng trước bước XSLT.</div>';return}
    box.innerHTML='<div class="actions" style="margin-top:0"><button class="ghost" id="cpFin">Sao chép</button><button class="ghost" id="dlFin">Tải .xml</button></div><div class="codeview" style="border:1px solid var(--line);border-radius:8px;overflow:auto">'+codeView(r.finance_xml)+'</div>';
    $('#cpFin').onclick=()=>navigator.clipboard.writeText(r.finance_xml).then(()=>toast('Đã sao chép Finance XML'));
    $('#dlFin').onclick=()=>{const a=document.createElement('a');a.href=URL.createObjectURL(new Blob([r.finance_xml],{type:'application/xml'}));a.download=(r.invoice?r.invoice.invoiceId:'finance')+'.xml';a.click()};
  }else if(state.resv==='invoice'){
    const v=r.invoice;
    if(!v){box.innerHTML='<div class="empty">Chưa có hóa đơn vì pipeline dừng trước khi Finance XML hợp lệ.</div>';return}
    box.innerHTML='<div class="inv"><header><div><small>HÓA ĐƠN HỌC PHÍ · FINANCE</small><h3>'+esc(v.customer.name)+'</h3><small>'+esc(v.customer.code)+' · '+esc(v.customer.email)+'</small></div><div class="id">'+esc(v.invoiceId)+'<br><span style="opacity:.8">ngày '+esc(v.issueDate)+' · '+esc(v.currency)+'</span></div></header>'+
      '<div class="meta"><div><small>Kỳ thanh toán</small>'+esc(v.period.name)+' <span class="code">('+esc(v.period.code)+')</span></div><div><small>Nguồn Academic</small><span class="code">'+esc(v.sourceRegistrationId)+'</span></div></div>'+
      '<table><thead><tr><th>#</th><th>Mã</th><th>Nội dung</th><th class="r">TC</th><th class="r">Đơn giá</th><th class="r">Thành tiền</th></tr></thead><tbody>'+
      v.lines.map(l=>'<tr><td>'+l.no+'</td><td class="code">'+esc(l.code)+'</td><td>'+esc(l.description)+'</td><td class="r">'+l.quantity+'</td><td class="r">'+money(l.unitPrice)+'</td><td class="r">'+money(l.amount)+'</td></tr>').join('')+
      '</tbody><tfoot><tr><td colspan="3">Tổng cộng</td><td class="r">'+v.totalQuantity+'</td><td></td><td class="r">'+money(v.totalAmount)+' ₫</td></tr></tfoot></table>'+
      '<div class="stat"><span style="color:var(--mute);font-size:12px">Trạng thái thanh toán do Finance quản lý</span><span class="stamp">'+esc(v.status)+'</span></div></div>';
  }else{
    const K={rename:'ĐỔI TÊN',copy:'SAO CHÉP',compute:'TÍNH TOÁN',format:'ĐỊNH DẠNG',const:'HẰNG',drop:'BỎ',attr:'PT → THUỘC TÍNH'};
    box.innerHTML='<table class="map"><thead><tr><th>Academic</th><th>Finance</th><th>Phép biến đổi</th></tr></thead><tbody>'+MAP.map(m=>'<tr><td>'+esc(m[0])+'</td><td>'+esc(m[1])+'</td><td><span class="kind '+m[3]+'">'+K[m[3]]+'</span><br>'+esc(m[2])+'</td></tr>').join('')+'</tbody></table>';
  }
}
$('#resbody').addEventListener('click',e=>{
  const li=e.target.closest('.errs li');
  if(li&&li.dataset.line>0&&(li.dataset.src==='parse'||li.dataset.src==='xsd_a'))jumpTo(+li.dataset.line);
});
const MAP=[
 ['@registrationId','@sourceRegistrationId','Sao chép nguyên giá trị','copy'],
 ["'INV-' + StudentId + '-' + SemesterId",'@invoiceId','Ghép chuỗi bằng attribute value template','compute'],
 ['@createdAt (xs:dateTime)','@issueDate (xs:date)','substring(@createdAt,1,10)','format'],
 ['—','@currency','Hằng VND qua xsl:param','const'],
 ['Student','Customer','Đổi tên phần tử','rename'],
 ['Student/StudentId','Customer/CustomerCode','Đổi tên + normalize-space','rename'],
 ['Student/FullName','Customer/CustomerName','Đổi tên','rename'],
 ['Student/Email','Customer/ContactEmail','Đổi tên','rename'],
 ['Student/Major','—','Finance không cần → loại bỏ','drop'],
 ['Semester/SemesterName','BillingPeriod (nội dung)','Đổi tên','rename'],
 ['Semester/SemesterId','BillingPeriod/@code','Phần tử → thuộc tính','attr'],
 ['Courses/Course','LineItems/Line','xsl:template match="a:Course"','rename'],
 ['position()','Line/@no','Đánh số thứ tự dòng','compute'],
 ['Course/CourseId','Line/ItemCode','Đổi tên','rename'],
 ['Course/CourseName','Line/Description','Đổi tên','rename'],
 ['Course/Credits','Line/Quantity[@unit="credit"]','Đổi tên + thêm thuộc tính unit','rename'],
 ['Course/TuitionPerCredit','Line/UnitPrice',"format-number(…,'0.00')",'format'],
 ['Credits × TuitionPerCredit','Line/Amount','Tính toán từng dòng','compute'],
 ['Σ Credits','Summary/TotalQuantity','sum()','compute'],
 ['Σ (Credits × TuitionPerCredit)','Summary/TotalAmount','Đệ quy cộng dồn (XSLT 1.0)','compute'],
 ['—','PaymentStatus','Hằng UNPAID','const']];

/* ---------- export ---------- */
const DEFAULT_SEL=['INT1448','INT1434','INT1313','INT1306','SKD1108'];
function buildExport(){
  const c=state.cat,fill=(id,arr)=>$(id).innerHTML=arr.map(o=>'<option value="'+esc(o[0])+'">'+esc(o[1])+'</option>').join('');
  fill('#exPreset',c.students.map(s=>[s.id,s.name+' – '+s.id]));
  fill('#exMajor',c.majors.map(m=>[m,m]));
  fill('#exSem',c.semesters.map(s=>[s.id,s.name+' ('+s.id+')']));
  $('#exCourses').innerHTML=c.courses.map(k=>'<label class="cr'+(DEFAULT_SEL.includes(k.code)?' on':'')+'"><input type="checkbox" value="'+k.code+'"'+(DEFAULT_SEL.includes(k.code)?' checked':'')+'><span><b>'+esc(k.name)+'</b><small><span class="cd">'+k.code+'</span> · '+k.credits+' tín chỉ · '+money(k.price)+' ₫/TC</small></span></label>').join('');
  const setStu=id=>{const s=c.students.find(x=>x.id===id);$('#exId').value=s.id;$('#exName').value=s.name;$('#exEmail').value=s.email;$('#exMajor').value=s.major};
  setStu(c.students[0].id);
  $('#exPreset').onchange=e=>setStu(e.target.value);
  $('#exCourses').addEventListener('change',e=>{e.target.closest('.cr').classList.toggle('on',e.target.checked);meter()});
  meter();
}
function selected(){return $$('#exCourses input:checked').map(i=>i.value)}
function meter(){
  const sel=selected(),cs=state.cat.courses.filter(k=>sel.includes(k.code));
  const cr=cs.reduce((a,k)=>a+k.credits,0),am=cs.reduce((a,k)=>a+k.credits*k.price,0),max=state.cat.maxCredits;
  $('#exCredits').innerHTML='<b>'+cr+'</b> / '+max+' tín chỉ · '+cs.length+' học phần';
  $('#exAmount').innerHTML='Học phí dự kiến <b>'+money(am)+' ₫</b>';
  $('#exFill').style.width=Math.min(100,cr/max*100)+'%';
  $('#exMeter').classList.toggle('over',cr>max);
  $('#exNote').textContent=cr>max?'Vượt trần '+max+' tín chỉ. XSD vẫn chấp nhận (chỉ giới hạn số phần tử), quy tắc BR-01 trong Pipeline sẽ chặn.':'Trong giới hạn BR-01 (≤ '+max+' tín chỉ/học kỳ).';
}
function exPayload(save){
  const sem=state.cat.semesters.find(s=>s.id===$('#exSem').value);
  return {student:{id:$('#exId').value,name:$('#exName').value,email:$('#exEmail').value,major:$('#exMajor').value},semester:sem,status:$('#exStatus').value,courses:selected(),save};
}
$('#exGen').onclick=async()=>{
  try{const j=await api('/api/export',exPayload(false));state.exOut=j.xml;$('#exPv').className='codeview';$('#exPv').innerHTML=codeView(j.xml);
    $('#exOpen').disabled=$('#exSave').disabled=false;$('#exMsg').textContent='Mã đăng ký '+j.registrationId}
  catch(e){toast(e.message)}
};
$('#exSave').onclick=async()=>{try{const j=await api('/api/export',exPayload(true));$('#exMsg').textContent='Đã lưu '+j.saved}catch(e){toast(e.message)}};
$('#exOpen').onclick=()=>{state.cur=null;markLib();showTab('pipe');setEd('xml');ta.value=state.exOut;state.errLines=new Set();updateGutter();run()};

/* ---------- batch ---------- */
$('#btnBatch').onclick=async()=>{
  const b=$('#btnBatch');b.disabled=true;b.textContent='Đang chạy…';
  try{
    const s=await api('/api/batch',{});
    const bad=s.total-s.as_expected;
    $('#batchMsg').innerHTML='Đã ghi <a href="/api/download?path=output/validation_results.json">validation_results.json</a> · <a href="/api/download?path=output/validation_results.txt">validation_results.txt</a>';
    $('#batchOut').innerHTML='<div class="tiles"><div class="tile"><small>Tổng tài liệu</small><b>'+s.total+'</b></div><div class="tile"><small>Đúng kỳ vọng</small><b style="color:var(--ok)">'+s.as_expected+'</b></div><div class="tile"><small>Sai kỳ vọng</small><b style="color:'+(bad?'var(--bad)':'var(--mute)')+'">'+bad+'</b></div><div class="tile"><small>Finance XML đã tạo</small><b style="color:var(--fin)">'+s.rows.filter(r=>r.finance_file).length+'</b></div></div>'+
    '<table class="bt"><thead><tr><th>Tài liệu</th>'+STEPS.map((x,i)=>'<th title="'+x[1]+'">'+(i+1)+'</th>').join('')+'<th>Dừng ở</th><th>Kỳ vọng</th><th>Kết luận</th></tr></thead><tbody>'+
    s.rows.map(r=>'<tr class="row" data-path="'+r.path+'"><td class="f">'+esc(r.name)+'</td>'+STEPS.map(x=>'<td><span class="pill '+r.statuses[x[0]]+'">'+IC[r.statuses[x[0]]]+'</span></td>').join('')+'<td>'+(r.failed_step?esc((STEPS.find(x=>x[0]===r.failed_step)||[0,r.failed_step])[1]):'—')+'</td><td style="color:var(--ink2)">'+esc(r.expected)+'</td><td><span class="chip '+(r.verdict?'pass':'fail')+'">'+(r.verdict?'ĐÚNG':'SAI')+'</span></td></tr>').join('')+'</tbody></table>'+
    '<p style="color:var(--mute);font-size:12px;margin-top:10px">Cột 1–6 tương ứng các bước: '+STEPS.map((x,i)=>(i+1)+' '+x[1]).join(' · ')+'. Nhấn vào một dòng để mở trong Pipeline.</p>';
  }catch(e){toast(e.message)}
  b.disabled=false;b.textContent='Chạy lại 15 tài liệu';
};
$('#batchOut').addEventListener('click',e=>{const r=e.target.closest('tr.row');if(r){showTab('pipe');openFile(r.dataset.path)}});

/* ---------- limits ---------- */
const LIMITS=[
 ['BR-01','Tổng tín chỉ trong học kỳ ≤ 24','XSD chỉ giới hạn SỐ phần tử Course (maxOccurs) và miền của từng Credits; không cộng giá trị của nhiều phần tử.',true],
 ['BR-02','SemesterId phải khớp SemesterName','Ràng buộc chéo giữa nội dung hai phần tử; XSD 1.0 không so sánh giá trị phần tử này với phần tử khác.',true],
 ['BR-03','Học phần tồn tại trong danh mục; tên, tín chỉ, đơn giá khớp danh mục','Cần dữ liệu bên ngoài tài liệu (CSDL/danh mục) – XSD chỉ biết nội dung tài liệu đang kiểm tra.',true],
 ['BR-04','Chỉ đăng ký APPROVED mới được lập hóa đơn','XSD chỉ biết status thuộc {PENDING, APPROVED, REJECTED}; ngữ cảnh quy trình nghiệp vụ không nằm trong lược đồ.',true],
 ['BR-05','Finance: Amount = Quantity × UnitPrice; TotalAmount = Σ Amount','XSD 1.0 không có biểu thức tính toán/assert (XSD 1.1 có xs:assert nhưng lxml/libxml2 chưa hỗ trợ).',true],
 ['BR-06','Không đăng ký trùng một học phần giữa nhiều tài liệu / nhiều lần gửi','xs:unique chỉ có hiệu lực trong MỘT tài liệu; cần CSDL hoặc sổ đăng ký.',false],
 ['BR-07','Điều kiện tiên quyết, trùng lịch học, sĩ số lớp','Phụ thuộc dữ liệu lịch học, kết quả học tập và sĩ số hiện tại.',false],
 ['BR-08','Sinh viên tồn tại, còn đang học, không nợ học phí kỳ trước','Cần tra cứu hệ thống học vụ/tài chính.',false],
 ['BR-09','createdAt nằm trong đợt đăng ký học phần','XSD chỉ kiểm tra là xs:dateTime hợp lệ, không so với lịch đăng ký.',false]];
function buildLimits(){
  $('#limitsPage').innerHTML='<h2>Kiểm tra hợp lệ (XSD) khác gì chuyển đổi (XSLT) – và XSD không làm được gì</h2><p class="lead">XSD trả lời «tài liệu có đúng khuôn mẫu không?» (đúng/sai, không sửa dữ liệu). XSLT trả lời «viết lại tài liệu này theo khuôn mẫu khác thế nào?» (sinh tài liệu mới, không tự kiểm tra hợp lệ). Hai bước bổ trợ nhau nên pipeline kiểm tra ở cả đầu vào lẫn đầu ra.</p>'+
  '<div class="two"><div class="box can"><h3>XSD kiểm tra được</h3><ul><li>Thứ tự, số lần xuất hiện của phần tử (xs:sequence, minOccurs/maxOccurs)</li><li>Kiểu dữ liệu: xs:integer, xs:decimal, xs:dateTime, xs:date…</li><li>Ràng buộc giá trị: pattern, min/max, enumeration, fractionDigits</li><li>Thuộc tính bắt buộc, namespace của phần tử</li><li>Tính duy nhất trong một tài liệu (xs:unique)</li></ul></div>'+
  '<div class="box cant"><h3>XSD không kiểm tra được</h3><ul><li>Phép tính và so sánh giữa nhiều phần tử/thuộc tính</li><li>Quy tắc cần dữ liệu ngoài tài liệu (CSDL, danh mục)</li><li>Ràng buộc giữa nhiều tài liệu hoặc theo thời gian</li><li>Quy tắc quy trình/trạng thái nghiệp vụ</li></ul></div></div>'+
  '<table class="bt lim"><thead><tr><th>Mã</th><th>Quy tắc nghiệp vụ nằm ngoài khả năng XSD</th><th>Vì sao XSD không biểu diễn được</th><th>Trong ứng dụng</th></tr></thead><tbody>'+
  LIMITS.map(l=>'<tr><td>'+l[0]+'</td><td>'+esc(l[1])+'</td><td style="color:var(--ink2)">'+esc(l[2])+'</td><td>'+(l[3]?'<span class="tag impl">Đã cài đặt kiểm tra</span>':'<span class="tag no">Chỉ nêu trong báo cáo</span>')+'</td></tr>').join('')+'</tbody></table>';
}

/* ---------- init ---------- */
async function init(){
  try{
    const [f,c]=await Promise.all([api('/api/files'),api('/api/catalog')]);
    state.files=f.items;state.cat=c;buildLib(f.groups);buildExport();buildLimits();renderStrip();renderRes();
    ['academic.xsd','finance.xsd','academic_to_finance.xslt'].forEach(n=>api('/api/source/'+n).then(j=>{state.src[n]=j.text;if(state.edv===n)setEd(n)}));
    const first=state.files.find(x=>x.group==='valid');if(first)await openFile(first.path);
  }catch(e){toast(e.message)}
}
init();
</script>
</body>
</html>
'''

if __name__ == "__main__":
    main()
