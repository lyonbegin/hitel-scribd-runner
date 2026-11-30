import base64
import io
import unittest
import zipfile
from runtime.artifact_receipt import describe_receipt, verify_bytes, ArtifactError

# Fixture matches the shape of the user-supplied successful image receipt.
# Identifiers, account paths and signed links are replaced with dummy values.
def receipt(name, size, mime=None):
    return {"status":"success","download_url":"https://example.invalid/artifact",
            "file_name":"example/"+name,"file_size_bytes":size,"mime_type":mime}

def workbook_bytes():
    out=io.BytesIO()
    with zipfile.ZipFile(out,"w",zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/><Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/></Types>')
        z.writestr("_rels/.rels", '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>')
        z.writestr("xl/workbook.xml", '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet name="Test" sheetId="1" r:id="rId1"/></sheets></workbook>')
        z.writestr("xl/_rels/workbook.xml.rels", '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/></Relationships>')
        z.writestr("xl/worksheets/sheet1.xml", '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData><row r="1"><c r="A1" t="inlineStr"><is><t>HITEL_TEST</t></is></c><c r="B1"><v>42</v></c></row></sheetData></worksheet>')
    return out.getvalue()

class ArtifactReceiptTests(unittest.TestCase):
    def test_observed_image_receipt_shape(self):
        r=describe_receipt(receipt("generated.png",1766952))
        self.assertEqual(r["kind"],"image")
        self.assertEqual(r["expected_bytes"],1766952)
        self.assertFalse(r["bytes_verified"])
        self.assertNotIn("download_url",r)
    def test_xlsx_bytes(self):
        data=workbook_bytes()
        r=verify_bytes(receipt("test.xlsx",len(data)),data)
        self.assertTrue(r["bytes_verified"])
        self.assertEqual(r["kind"],"file")
        self.assertEqual(len(r["sha256"]),64)
    def test_png_bytes(self):
        data=base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aQ9sAAAAASUVORK5CYII=")
        self.assertTrue(verify_bytes(receipt("test.png",len(data)),data)["bytes_verified"])
    def test_intermediate_not_success(self):
        r=receipt("test.png",10);r["status"]="intermediate"
        with self.assertRaises(ArtifactError):describe_receipt(r)
    def test_truncated_bytes_rejected(self):
        data=workbook_bytes()
        with self.assertRaises(ArtifactError):verify_bytes(receipt("test.xlsx",len(data)),data[:-1])
    def test_html_error_not_file(self):
        data=b"<html>login required</html>"
        with self.assertRaises(ArtifactError):verify_bytes(receipt("test.xlsx",len(data)),data)
    def test_mime_conflict(self):
        with self.assertRaises(ArtifactError):describe_receipt(receipt("test.png",10,"text/html"))
    def test_incomplete_receipt(self):
        with self.assertRaises(ArtifactError):describe_receipt({"status":"success"})
    def test_invalid_scheme(self):
        r=receipt("test.png",10);r["download_url"]="file:///test.png"
        with self.assertRaises(ArtifactError):describe_receipt(r)
    def test_size_invalid(self):
        with self.assertRaises(ArtifactError):describe_receipt(receipt("test.png",True))
if __name__=="__main__":unittest.main()
