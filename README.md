# Academic ⇄ Finance · XML Lab

**Chủ đề 13 – Tích hợp ứng dụng sử dụng XML, XSD và XSLT**
Sinh viên: Trần Văn Hoàng – B24DCCC130 – Học viện Công nghệ Bưu chính Viễn thông (PTIT)

Ứng dụng mẫu Academic xuất thông tin đăng ký học phần dưới dạng XML, kiểm tra bằng XSD, chuyển đổi
bằng XSLT sang cấu trúc hóa đơn mà Finance yêu cầu, rồi kiểm tra lại đầu ra.

## Chạy

Yêu cầu: Python 3.9+ và thư viện `lxml`.

```bash
pip install -r requirements.txt
python app.py                  # giao diện web: http://127.0.0.1:8013
python app.py --batch          # chạy 15 XML mẫu, ghi kết quả vào output/
python app.py --check data/valid/valid_01_tran_van_hoang.xml
python app.py --export B24DCCC130
```

Trên Windows có thể chạy `run.bat`; trên Linux/macOS chạy `./run.sh`.

## Cấu trúc

| Tệp / thư mục | Vai trò |
|---|---|
| `app.py` | Toàn bộ mã nguồn: pipeline, máy chủ web, giao diện, dòng lệnh |
| `schemas/academic.xsd` | XSD của tài liệu đăng ký học phần Academic |
| `schemas/finance.xsd` | XSD của hóa đơn Finance (kiểm tra kết quả XSLT) |
| `xslt/academic_to_finance.xslt` | XSLT 1.0 chuyển Academic → Finance |
| `data/valid/` | 5 XML hợp lệ |
| `data/invalid/` | 6 XML không hợp lệ (thiếu phần tử, vượt miền, sai kiểu, trùng khóa, sai namespace, không well-formed) |
| `data/business_rules/` | 4 XML hợp lệ theo XSD nhưng vi phạm quy tắc nghiệp vụ (BR-01…BR-04) |
| `output/` | Kết quả: `validation_results.json/.txt`, `finance/*.finance.xml` |

## Pipeline 6 bước

1. **Parse XML** – kiểm tra well-formed; từ chối DOCTYPE/DTD (chống XXE).
2. **Academic XSD** – cấu trúc, kiểu dữ liệu, pattern, min/max, enumeration, `xs:unique`.
3. **Quy tắc nghiệp vụ** – các quy tắc XSD không biểu diễn được: BR-01 tổng tín chỉ ≤ 24,
   BR-02 SemesterId khớp SemesterName, BR-03 khớp danh mục học phần, BR-04 chỉ đăng ký APPROVED.
4. **XSLT** – tạo Finance XML.
5. **Finance XSD** – kiểm tra đầu ra.
6. **Đối soát** – Amount = Quantity × UnitPrice, TotalAmount = Σ Amount, bảo toàn định danh.

Giao diện web gồm 4 trang: *Pipeline* (soạn/chạy XML, xem lỗi theo dòng, Finance XML, hóa đơn, ánh xạ trường),
*Xuất đăng ký* (dựng Academic XML từ danh mục), *Kiểm thử hàng loạt* và *Giới hạn của XSD*.

## Chạy bằng công cụ ngoài (không cần ứng dụng)

```bash
xmllint --noout --schema schemas/academic.xsd data/valid/valid_01_tran_van_hoang.xml
xsltproc xslt/academic_to_finance.xslt data/valid/valid_01_tran_van_hoang.xml > hoadon.xml
xmllint --noout --schema schemas/finance.xsd hoadon.xml
```

## Lưu ý

Máy chủ chỉ lắng nghe `127.0.0.1`. Danh mục học phần và dữ liệu sinh viên là dữ liệu mô phỏng phục vụ học tập.
# Academic-Finance-Integration
