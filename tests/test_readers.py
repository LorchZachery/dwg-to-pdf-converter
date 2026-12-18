"""DWG and DXF readers on real files from other projects, plus damaged and wrong inputs."""
import os
import random
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "skills", "dwg-to-pdf-converter", "scripts"))
import dwgkit  # noqa: E402
import pages  # noqa: E402
import scene  # noqa: E402
from dwgread import DwgReader  # noqa: E402

FIX = os.path.join(HERE, "fixtures")


def load(name):
    with open(os.path.join(FIX, name), "rb") as fh:
        return fh.read()


def model_counts(dr):
    return dr.counts(dr.model_block())


class Dwg(unittest.TestCase):
    def test_r2000_and_r2007_read_every_object(self):
        # R2000 uses plain sections, R2007 Reed-Solomon + its own compression: both must read cleanly.
        for name, ver in (("acadsharp_sample_AC1015.dwg", "AC1015"), ("acadsharp_sample_AC1021.dwg", "AC1021")):
            r = DwgReader(load(name))
            dr = r.read()
            self.assertEqual(dr.version, ver)
            self.assertEqual(r.failed, {}, name)
            self.assertGreater(len(dr.entities), 300)

    def test_same_drawing_in_two_versions_has_same_model(self):
        a = model_counts(dwgkit.open_drawing(load("acadsharp_sample_AC1015.dwg")))
        b = model_counts(dwgkit.open_drawing(load("acadsharp_sample_AC1021.dwg")))
        self.assertEqual(a, b)
        self.assertGreaterEqual(a.get("LINE", 0), 1)

    def test_r2018_real_sheet_layers_blocks_attributes(self):
        r = DwgReader(load("cadcraft_07-cover-sheet-a.dwg"))
        dr = r.read()
        self.assertEqual(dr.version, "AC1032")
        self.assertEqual(r.failed, {})
        names = {l.name for l in dr.layers.values()}
        self.assertIn("GA-Deckblatt", names)
        lays = [l.name for l, _b in dr.layout_list()]
        self.assertEqual(lays, ["DIN-A2"])
        lay = dr.layout_list()[0][0]
        self.assertEqual((round(lay.paper_w), round(lay.paper_h)), (420, 594))
        atts = [e for e in dr.entities.values() if e.kind == "ATTRIB"]
        self.assertTrue(any(a.text == "Musterbüro GA-Planung" for a in atts))

    def test_multileaders_tables_mlines_wipeouts_are_drawn(self):
        dr = dwgkit.open_drawing(load("acadsharp_sample_AC1021.dwg"))
        ml = [e for e in dr.entities.values() if e.kind == "MULTILEADER"]
        self.assertEqual(len(ml), 15)
        self.assertTrue(any(e.text == "MULTILEADER TEST" for e in ml))
        self.assertTrue(all(e.roots for e in ml))
        tables = [e for e in dr.entities.values() if e.kind == "INSERT" and dr.blocks.get(e.block) is not None
                  and dr.blocks[e.block].name.startswith("*T")]
        self.assertEqual(len(tables), 2)
        sc = scene.Builder(dr).model()
        for kind in ("MULTILEADER", "MLINE", "WIPEOUT"):
            self.assertGreaterEqual(sc.counts.get(kind, 0), 1, kind)
        self.assertNotIn("MULTILEADER", dr.skipped)
        texts = {p[5] for p in sc.prims if p[0] == "T"}
        self.assertIn("MULTILEADER TEST", texts)

    def test_text_is_decoded_with_umlauts(self):
        dr = dwgkit.open_drawing(load("cadcraft_02-ahu-schema-a.dwg"))
        texts = {getattr(e, "text", "") for e in dr.entities.values()}
        self.assertIn("Mustergebäude", texts)


class Dxf(unittest.TestCase):
    def test_binary_r12_dxf(self):
        dr = dwgkit.open_drawing(load("acadsharp_sample_AC1009_binary.dxf"))
        self.assertEqual(dr.source_format, "DXF")
        self.assertGreater(len(dr.entities), 50)

    def test_inserts_with_attributes(self):
        dr = dwgkit.open_drawing(load("ezdxf_multi_insert_with_attribs.dxf"))
        ins = [e for e in dr.entities.values() if e.kind == "INSERT"]
        self.assertTrue(ins)
        self.assertTrue(any(c.kind == "ATTRIB" for e in ins for c in e.children))

    def test_tiny_handwritten_dxf(self):
        dxf = "0\nSECTION\n2\nENTITIES\n0\nLINE\n8\nWalls\n10\n0\n20\n0\n11\n100\n21\n50\n0\nTEXT\n8\nNotes\n" \
              "10\n5\n20\n5\n40\n2.5\n1\nKitchen\n0\nENDSEC\n0\nEOF\n"
        dr = dwgkit.open_drawing(dxf.encode())
        kinds = sorted(e.kind for e in dr.entities.values())
        self.assertEqual(kinds, ["LINE", "TEXT"])
        sc = scene.Builder(dr).model()
        box, _far = scene.extents(sc.prims)
        self.assertAlmostEqual(box[2], 100, places=3)
        self.assertTrue(any(p[0] == "T" and p[5] == "Kitchen" for p in sc.prims))


class BadInput(unittest.TestCase):
    def expect(self, data, words):
        with self.assertRaises(dwgkit.InputError) as cm:
            dwgkit.open_drawing(data)
        self.assertIn(words, str(cm.exception))

    def test_wrong_file_types(self):
        self.expect(b"%PDF-1.7\n...", "PDF")
        self.expect(b"PK\x03\x04" + b"\0" * 40, "zip")
        self.expect(b"hello world" * 10, "not a DWG")

    def test_old_r12_dwg_explains(self):
        self.expect(b"AC1009" + b"\0" * 200, "too old")

    def test_cut_off_and_corrupted_files_never_crash(self):
        random.seed(7)
        for name in ("acadsharp_sample_AC1021.dwg", "cadcraft_07-cover-sheet-a.dwg",
                     "ezdxf_multi_insert_with_attribs.dxf"):
            data = load(name)
            for i in range(12):
                b = bytearray(data)
                if i % 2:
                    b = b[:random.randrange(len(b))]
                else:
                    for _ in range(random.choice([1, 20])):
                        b[random.randrange(len(b))] = random.randrange(256)
                try:
                    dr = dwgkit.open_drawing(bytes(b))
                    for _n, sc in dwgkit.build_pages(dr):
                        pages.layout_page(sc)
                except dwgkit.InputError:
                    pass


if __name__ == "__main__":
    unittest.main()


def binary_dxf(tags):
    """Write (code, value) tags as a binary DXF with 2-byte group codes."""
    import struct as st
    out = bytearray(b"AutoCAD Binary DXF\r\n\x1a\x00")
    for c, v in tags:
        out += st.pack("<h", c)
        if 310 <= c <= 319:
            out += bytes([len(v)]) + v
        elif isinstance(v, float):
            out += st.pack("<d", v)
        elif isinstance(v, int):
            out += st.pack("<h", v)
        else:
            out += (v if isinstance(v, bytes) else v.encode("cp1252")) + b"\0"
    return bytes(out)


class FreshAgentFindings(unittest.TestCase):
    """Regressions for what the first real-file test found."""

    def test_binary_dxf_with_binary_chunks_and_ansi_text(self):
        data = binary_dxf([(0, "SECTION"), (2, "ENTITIES"),
                           (0, "LINE"), (8, "0"), (310, b"\x00\x01\x02\x00\xff"), (10, 0.0), (20, 0.0), (11, 5.0),
                           (21, 0.0), (0, "TEXT"), (8, "0"), (10, 1.0), (20, 1.0), (40, 2.0), (1, "\xd825".encode("cp1252")),
                           (0, "ENDSEC"), (0, "EOF")])
        dr = dwgkit.open_drawing(data)
        self.assertEqual(sorted(e.kind for e in dr.entities.values()), ["LINE", "TEXT"])
        self.assertIn("\u00d825", {getattr(e, "text", "") for e in dr.entities.values()})

    def test_dxf_layout_name_is_not_the_page_setup_name(self):
        dxf = ("0\nSECTION\n2\nOBJECTS\n0\nLAYOUT\n5\n1F\n100\nAcDbPlotSettings\n1\n\n4\nA4\n44\n297\n45\n210\n"
               "100\nAcDbLayout\n1\nSheet A\n71\n1\n0\nENDSEC\n0\nEOF\n")
        dr = dwgkit.open_drawing(dxf.encode())
        self.assertEqual([l.name for l in dr.layouts.values()], ["Sheet A"])

    def test_dimension_without_block_is_drawn_with_its_value(self):
        dxf = ("0\nSECTION\n2\nENTITIES\n0\nDIMENSION\n8\n0\n70\n0\n1\n<>\n10\n0\n20\n5\n13\n0\n23\n0\n14\n10\n24\n0\n"
               "0\nENDSEC\n0\nEOF\n")
        dr = dwgkit.open_drawing(dxf.encode())
        sc = scene.Builder(dr).model()
        self.assertEqual([p[5] for p in sc.prims if p[0] == "T"], ["10"])
        self.assertGreaterEqual(sum(1 for p in sc.prims if p[0] == "L"), 3)
        self.assertNotIn("DIMENSION (drawn as text only)", sc.not_drawn)

    def test_dwg_units_come_from_the_header(self):
        self.assertEqual(dwgkit.open_drawing(load("acadsharp_sample_AC1021.dwg")).insunits, 1)
        self.assertEqual(dwgkit.open_drawing(load("acadsharp_sample_AC1015.dwg")).insunits, 1)
        self.assertEqual(dwgkit.open_drawing(load("cadcraft_07-cover-sheet-a.dwg")).insunits, 4)

    def test_yellow_stays_yellow_on_paper(self):
        r, g, b = scene.plot_rgb(scene.aci_rgb(2), "color")
        self.assertGreater(r, 100)
        self.assertGreater(g, 100)
        self.assertLess(b, 50)
        self.assertEqual(scene.plot_rgb(scene.aci_rgb(7), "color"), (0, 0, 0))

    def test_empty_and_picture_files(self):
        with self.assertRaises(dwgkit.InputError) as cm:
            dwgkit.open_drawing(b"")
        self.assertIn("empty", str(cm.exception))
        with self.assertRaises(dwgkit.InputError) as cm:
            dwgkit.open_drawing(b"\xff\xd8\xff\xe0" + b"\0" * 50)
        self.assertIn("JPEG", str(cm.exception))

    def test_cut_off_dxf_is_reported(self):
        dxf = "0\nSECTION\n2\nENTITIES\n0\nLINE\n8\n0\n10\n0\n20\n0\n11\n1\n21\n1\n"
        dr = dwgkit.open_drawing(dxf.encode())
        self.assertTrue(any("ends early" in n for n in dr.notes))
