"""convert.py, info.py and extract.py end to end on real drawings."""
import csv
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
import zipfile
import zlib
from xml.dom import minidom

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.join(HERE, "..", "skills", "dwg-to-pdf-converter", "scripts")
FIX = os.path.join(HERE, "fixtures")


def run(script, *args):
    p = subprocess.run([sys.executable, os.path.join(SCRIPTS, script)] + list(args), capture_output=True,
                       text=True, timeout=600)
    return p.returncode, p.stdout, p.stderr


def fx(name):
    return os.path.join(FIX, name)


def pdf_pages(path):
    with open(path, "rb") as fh:
        data = fh.read()
    return len(re.findall(rb"/Type /Page\b(?!s)", data)), data


def pdf_text(data):
    out = b""
    for m in re.finditer(rb"stream\n(.*?)\nendstream", data, re.S):
        try:
            out += zlib.decompress(m.group(1))
        except zlib.error:
            pass
    return out


class Convert(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.out = os.path.join(self.tmp, "out")

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def test_real_sheet_to_pdf_model_and_layout(self):
        code, out, err = run("convert.py", fx("cadcraft_02-ahu-schema-a.dwg"), "-o", self.out)
        self.assertEqual(code, 0, err + out)
        n, data = pdf_pages(os.path.join(self.out, "cadcraft_02-ahu-schema-a.pdf"))
        self.assertEqual(n, 2)
        self.assertIn("DIN-A2 (594x420 mm)", out)
        content = pdf_text(data)
        self.assertIn("Mustergeb\xe4ude".encode("cp1252"), content)
        self.assertIn(b"Regeldiagramm R1", content)
        # The A2 layout page is 594 x 420 mm in points.
        self.assertIn(b"/MediaBox [0 0 1683.78 1190.551]", data)

    def test_svg_and_png_per_page(self):
        code, out, err = run("convert.py", fx("cadcraft_07-cover-sheet-a.dwg"), "-o", self.out, "--to", "svg,png",
                             "--layout", "layouts", "--dpi", "50")
        self.assertEqual(code, 0, err + out)
        svg = os.path.join(self.out, "cadcraft_07-cover-sheet-a.svg")
        doc = minidom.parse(svg)
        root = doc.documentElement
        self.assertEqual(root.getAttribute("width"), "594mm")
        self.assertIn("Lageplan:", [t.firstChild.data for t in doc.getElementsByTagName("text") if t.firstChild])
        with open(os.path.join(self.out, "cadcraft_07-cover-sheet-a.png"), "rb") as fh:
            png = fh.read()
        self.assertTrue(png.startswith(b"\x89PNG\r\n\x1a\n"))
        w, h = struct.unpack(">II", png[16:24])
        self.assertEqual((w, h), (1169, 827))

    def test_every_version_converts(self):
        for name in ("acadsharp_sample_AC1015.dwg", "acadsharp_sample_AC1021.dwg", "acadsharp_export_sample.dwg",
                     "acadsharp_sample_AC1009_binary.dxf", "ezdxf_multi_insert_with_attribs.dxf"):
            out = os.path.join(self.tmp, name)
            code, so, err = run("convert.py", fx(name), "-o", out, "--json")
            self.assertEqual(code, 0, name + err + so)
            s = json.loads(so)
            self.assertEqual(s["converted"], 1)
            self.assertTrue(os.path.getsize(os.path.join(out, s["files"][0]["outputs"][0])) > 1000)

    def test_export_sample_has_all_layouts(self):
        code, out, err = run("convert.py", fx("acadsharp_export_sample.dwg"), "-o", self.out, "--json")
        s = json.loads(out)
        names = [p["name"] for p in s["files"][0]["pages"]]
        self.assertEqual(names[0], "Model")
        for want in ("text_sample", "line-types", "hatch", "dimensions"):
            self.assertIn(want, names)

    def test_one_layout_by_name_and_unknown_name(self):
        code, out, err = run("convert.py", fx("acadsharp_export_sample.dwg"), "-o", self.out, "--layout", "hatch")
        self.assertEqual(code, 0, err)
        n, _ = pdf_pages(os.path.join(self.out, "acadsharp_export_sample.pdf"))
        self.assertEqual(n, 1)
        code, out, err = run("convert.py", fx("acadsharp_export_sample.dwg"), "-o", self.out, "--layout", "nope",
                             "--overwrite")
        self.assertEqual(code, 1)
        self.assertIn("no layout named 'nope'", out)

    def test_refuses_to_overwrite_then_overwrites(self):
        args = [fx("ezdxf_multi_insert_with_attribs.dxf"), "-o", self.out]
        self.assertEqual(run("convert.py", *args)[0], 0)
        code, out, _ = run("convert.py", *args)
        self.assertEqual(code, 1)
        self.assertIn("--overwrite", out)
        self.assertEqual(run("convert.py", *args, "--overwrite")[0], 0)

    def test_zip_and_folder_with_a_bad_file_gives_partial_exit(self):
        z = os.path.join(self.tmp, "drawings.zip")
        with zipfile.ZipFile(z, "w") as zf:
            zf.write(fx("ezdxf_multi_insert_with_attribs.dxf"), "a/plan.dxf")
            zf.writestr("a/broken.dwg", b"AC1032" + b"\0" * 100)
            zf.writestr("__MACOSX/a/._plan.dxf", b"junk")
        code, out, err = run("convert.py", z, "-o", self.out, "--json")
        self.assertEqual(code, 3, err)
        s = json.loads(out)
        self.assertEqual((s["converted"], s["failed"]), (1, 1))
        with open(os.path.join(self.out, "conversion-report.csv"), encoding="utf-8") as fh:
            rows = list(csv.DictReader(fh))
        self.assertEqual(len(rows), 2)

    def test_same_name_dwg_and_dxf_do_not_collide(self):
        d = os.path.join(self.tmp, "in")
        os.makedirs(d)
        shutil.copy(fx("acadsharp_sample_AC1009_binary.dxf"), os.path.join(d, "plan.dxf"))
        shutil.copy(fx("cadcraft_07-cover-sheet-a.dwg"), os.path.join(d, "plan.dwg"))
        code, out, err = run("convert.py", d, "-o", self.out)
        self.assertEqual(code, 0, out + err)
        self.assertEqual(sorted(f for f in os.listdir(self.out) if f.endswith(".pdf")), ["plan-dxf.pdf", "plan.pdf"])

    def test_paper_scale_and_mono(self):
        code, out, err = run("convert.py", fx("cadcraft_07-cover-sheet-a.dwg"), "-o", self.out, "--layout", "model",
                             "--paper", "a1", "--scale", "1:1", "--units", "mm", "--colors", "mono", "--json")
        self.assertEqual(code, 0, err)
        s = json.loads(out)
        self.assertEqual(s["files"][0]["pages"][0]["paper_mm"], [841, 594])
        _n, data = pdf_pages(os.path.join(self.out, "cadcraft_07-cover-sheet-a.pdf"))
        colors = set(re.findall(rb"([\d.]+ [\d.]+ [\d.]+) R[Gg]", pdf_text(data)))
        self.assertEqual(colors, {b"0 0 0"})

    def test_hidden_layers_and_empty_result(self):
        code, out, err = run("convert.py", fx("ezdxf_multi_insert_with_attribs.dxf"), "-o", self.out,
                             "--layers", "NO_SUCH_LAYER")
        self.assertEqual(code, 1)
        self.assertIn("nothing to draw", out)

    def test_bad_arguments(self):
        self.assertEqual(run("convert.py", fx("cadcraft_07-cover-sheet-a.dwg"), "-o", self.out, "--paper", "b9")[0], 1)
        self.assertEqual(run("convert.py", os.path.join(self.tmp, "missing.dwg"), "-o", self.out)[0], 1)
        code, out, err = run("convert.py", "--help")
        self.assertEqual(code, 0)
        self.assertIn("--layout", out)


class Info(unittest.TestCase):
    def test_markdown(self):
        code, out, err = run("info.py", fx("cadcraft_07-cover-sheet-a.dwg"))
        self.assertEqual(code, 0, err)
        self.assertIn("DWG AC1032 (R2018)", out)
        self.assertIn("DIN-A2 (A2, 594x420 mm, 2 viewport(s)", out)

    def test_json_many(self):
        code, out, err = run("info.py", FIX, "--json", "--layers", "--blocks")
        self.assertEqual(code, 0, err)
        recs = json.loads(out)
        self.assertEqual(len(recs), 7)
        r = [x for x in recs if x["file"] == "acadsharp_sample_AC1021.dwg"][0]
        self.assertEqual(r["release"], "R2007")
        self.assertEqual(r["unreadable_objects"], 0)
        self.assertTrue(r["layers"])


class Extract(unittest.TestCase):
    def test_title_block_attributes_to_csv(self):
        tmp = tempfile.mkdtemp()
        try:
            code, out, err = run("extract.py", fx("cadcraft_07-cover-sheet-a.dwg"), "-o", tmp, "--what", "all")
            self.assertEqual(code, 0, err)
            with open(os.path.join(tmp, "attributes.csv"), encoding="utf-8-sig") as fh:
                rows = list(csv.DictReader(fh))
            self.assertTrue(any(r.get("AN1") == "Musterbüro GA-Planung" for r in rows))
            for t in ("text", "blocks", "layers"):
                self.assertTrue(os.path.exists(os.path.join(tmp, t + ".csv")))
        finally:
            shutil.rmtree(tmp)

    def test_stdout_markdown(self):
        code, out, err = run("extract.py", fx("ezdxf_multi_insert_with_attribs.dxf"), "--what", "attributes",
                             "--stdout")
        self.assertEqual(code, 0, err)
        self.assertIn("## attributes", out)
        self.assertIn("| file | sheet | block |", out)



class Reruns(unittest.TestCase):
    def test_rerun_keeps_the_first_report(self):
        tmp = tempfile.mkdtemp()
        try:
            args = [fx("ezdxf_multi_insert_with_attribs.dxf"), "-o", tmp]
            self.assertEqual(run("convert.py", *args)[0], 0)
            self.assertEqual(run("convert.py", *args)[0], 1)
            with open(os.path.join(tmp, "conversion-report.csv"), encoding="utf-8") as fh:
                self.assertIn(",ok,", fh.read())
            self.assertTrue(os.path.exists(os.path.join(tmp, "conversion-report-2.csv")))
        finally:
            shutil.rmtree(tmp)

    def test_tiny_drawing_on_big_paper_gets_a_note(self):
        tmp = tempfile.mkdtemp()
        try:
            code, out, err = run("convert.py", fx("cadcraft_07-cover-sheet-a.dwg"), "-o", tmp, "--layout", "model",
                                 "--paper", "a0", "--scale", "1:10")
            self.assertEqual(code, 0, err)
            self.assertIn("less than 2%", out)
        finally:
            shutil.rmtree(tmp)


FORMULA_DXF = (b"0\nSECTION\n2\nENTITIES\n"
               b"0\nTEXT\n8\n0\n10\n0\n20\n0\n40\n2.5\n1\n=HYPERLINK(\"http://x\",\"y\")\n"
               b"0\nTEXT\n8\n0\n10\n5\n20\n5\n40\n2.5\n1\n-12.5\n0\nENDSEC\n0\nEOF\n")


class ReviewFixes(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def test_csv_text_that_looks_like_a_formula_is_neutralized(self):
        src = os.path.join(self.tmp, "f.dxf")
        with open(src, "wb") as fh:
            fh.write(FORMULA_DXF)
        out = os.path.join(self.tmp, "x")
        self.assertEqual(run("extract.py", src, "-o", out)[0], 0)
        with open(os.path.join(out, "text.csv"), encoding="utf-8-sig") as fh:
            texts = {r["text"] for r in csv.DictReader(fh)}
        self.assertIn("'=HYPERLINK(\"http://x\",\"y\")", texts)
        self.assertIn("-12.5", texts)   # plain negative numbers stay numbers

    def test_extract_keeps_going_after_an_unexpected_error(self):
        sys.path.insert(0, SCRIPTS)
        import extract
        from unittest import mock
        boom = mock.Mock(side_effect=RuntimeError("boom"))
        with mock.patch.dict(extract.FUNCS, {"text": boom}):
            code = extract.main([fx("ezdxf_multi_insert_with_attribs.dxf"), "--stdout", "--what", "text"])
        self.assertEqual(code, 1)   # reported as a failed file, not a traceback

    def test_info_keeps_going_after_an_unexpected_error(self):
        sys.path.insert(0, SCRIPTS)
        import info
        from unittest import mock
        with mock.patch.object(info, "describe", side_effect=RuntimeError("boom")):
            self.assertEqual(info.main([fx("ezdxf_multi_insert_with_attribs.dxf"), "--json"]), 1)

    def test_extract_does_not_replace_files_without_overwrite(self):
        out = os.path.join(self.tmp, "x")
        os.makedirs(out)
        with open(os.path.join(out, "text.csv"), "w") as fh:
            fh.write("mine")
        args = [fx("ezdxf_multi_insert_with_attribs.dxf"), "-o", out]
        self.assertEqual(run("extract.py", *args)[0], 1)
        with open(os.path.join(out, "text.csv")) as fh:
            self.assertEqual(fh.read(), "mine")
        self.assertEqual(run("extract.py", *args, "--overwrite")[0], 0)

    def test_margin_too_big_is_refused(self):
        code, out, err = run("convert.py", fx("ezdxf_multi_insert_with_attribs.dxf"), "-o", self.tmp,
                             "--margin", "200")
        self.assertEqual(code, 1)
        self.assertIn("--margin", err)


if __name__ == "__main__":
    unittest.main()
