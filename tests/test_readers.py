"""DWG and DXF readers on real files from other projects, plus damaged and wrong inputs."""
import math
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


# ------------------------------------------------------------------ crafted damaged DWG files (review fixes)
def _first_object(data):
    import dwgread
    r = DwgReader(bytes(data))
    r.read_sections()
    r.read_classes()
    r.read_handles()
    h0 = sorted(r.hmap)[0]
    off = r.hmap[h0]
    b = dwgread.Bits(bytes(data), off * 8, 2)
    b.ms()
    return h0, off, b.pos


def _put_bits(data, start, bits):
    for k, bit in enumerate(bits):
        p = start + k
        if bit:
            data[p >> 3] |= 0x80 >> (p & 7)
        else:
            data[p >> 3] &= ~(0x80 >> (p & 7)) & 0xFF


def _bits(*pairs):
    out = []
    for v, n in pairs:
        out.extend((v >> (n - 1 - k)) & 1 for k in range(n))
    return out


def _bs(v):   # BitShort written as 00 + little-endian 16 bits
    w = (v & 0xFFFF).to_bytes(2, "little")
    return [(0, 2), (w[0], 8), (w[1], 8)]


class DamagedDwg(unittest.TestCase):
    def _info_finishes(self, data):
        import subprocess
        import tempfile
        with tempfile.NamedTemporaryFile(suffix=".dwg", delete=False) as fh:
            fh.write(data)
        try:
            p = subprocess.run([sys.executable, os.path.join(HERE, "..", "skills", "dwg-to-pdf-converter", "scripts",
                                                             "info.py"), fh.name], capture_output=True, timeout=60)
            return p.returncode
        finally:
            os.remove(fh.name)

    def test_negative_extended_data_size_does_not_loop_forever(self):
        data = bytearray(load("acadsharp_sample_AC1015.dwg"))
        _h0, _off, start = _first_object(data)
        # LINE whose extended-data sizes jump back to the first record: 27, 22, 22, -84
        _put_bits(data, start, _bits((1, 2), (19, 8), (0, 32), (1, 8), (5, 8)))
        for pos, size in ((58, 27), (300, 22), (502, 22), (704, -84)):
            _put_bits(data, start + pos, _bits(*_bs(size)))
        for pos in (76, 318, 520, 722):
            _put_bits(data, start + pos, _bits((0, 8)))
        self.assertIn(self._info_finishes(bytes(data)), (0, 1))   # finishes, used to hang

    def test_many_handles_on_one_huge_object_stay_fast(self):
        import struct
        import time
        data = bytearray(load("acadsharp_sample_AC1015.dwg"))
        h0, off, start = _first_object(data)
        # LWPOLYLINE claiming 5 million vertices, then 30 handles that all point at it
        v = 5_000_000
        bits = _bits(*_bs(77), (0, 32), (1, 8), (5, 8), (2, 2), (0, 1), (1, 2), (2, 2), (1, 1), (2, 2), (1, 2),
                     (0, 2), (0, 2), (2, 2), (0, 8), (2, 2), (0, 2), (v & 0xFF, 8), ((v >> 8) & 0xFF, 8),
                     ((v >> 16) & 0xFF, 8), (v >> 24, 8), (0, 64), (0, 64))
        _put_bits(data, start, bits)
        p0 = (start + len(bits) + 7) // 8
        data[p0:] = bytes(len(data) - p0)

        def mc(x):
            o = bytearray()
            while True:
                c, x = x & 0x7F, x >> 7
                o.append(c | 0x80 if x else c)
                if not x:
                    return o

        def smc(x):
            o = bytearray()
            while x >= 0x40:
                o.append((x & 0x7F) | 0x80)
                x >>= 7
            o.append(x)
            return o
        cur = mc(h0) + smc(off) + (mc(1) + smc(0)) * 29
        page = struct.pack(">H", len(cur) + 2) + cur + b"\0\0" + b"\x00\x02\0\0"
        seek = len(data)
        data += page
        for k in range(struct.unpack_from("<i", data, 0x15)[0]):
            num, _s, _z = struct.unpack_from("<Bii", data, 0x19 + 9 * k)
            if num == 2:
                struct.pack_into("<Bii", data, 0x19 + 9 * k, num, seek, len(page))
        t = time.time()
        try:
            dwgkit.open_drawing(bytes(data))
        except dwgkit.InputError:
            pass
        self.assertLess(time.time() - t, 5)   # used to take about a second per handle

    def test_long_compressed_run_is_refused_quickly(self):
        import dwgread
        import time
        d = bytes([0x01, 1, 2, 3, 4, 0x20]) + bytes(2_000_000) + bytes([0x01, 0x00, 0x00, 0x11])
        t = time.time()
        with self.assertRaises(dwgread.DwgError):
            dwgread.lz18(d, 0, 0x7400)
        self.assertLess(time.time() - t, 3)   # used to build a 500 MB buffer first (10 s)

    def test_impossible_page_map_size_is_refused(self):
        import struct
        data = bytearray(load("acadsharp_sample_AC1021.dwg"))
        dec = bytearray(3 * 239)
        struct.pack_into("<i", dec, 24, -1)
        q = [0] * 34
        q[3], q[10], q[11] = 1, 1_000_000_000, 0x100
        struct.pack_into("<34Q", dec, 32, *q)
        for k in range(len(dec)):
            i, j = divmod(k, 239)
            data[0x80 + i + 3 * j] = dec[k]
        with self.assertRaises(dwgkit.InputError) as cm:   # used to allocate gigabytes first
            dwgkit.open_drawing(bytes(data))
        self.assertIn("impossible", str(cm.exception))

    def test_bit_reader_refuses_negative_positions(self):
        import dwgread
        b = dwgread.Bits(b"\xff" * 8)
        b.pos = -8
        with self.assertRaises(dwgread.DwgError):
            b.bits(8)


def _dxf(entities, blocks="", ver="AC1015", extra_header=""):
    return ("0\nSECTION\n2\nHEADER\n9\n$ACADVER\n1\n%s\n%s0\nENDSEC\n0\nSECTION\n2\nBLOCKS\n%s0\nENDSEC\n"
            "0\nSECTION\n2\nENTITIES\n%s0\nENDSEC\n0\nEOF\n") % (ver, extra_header, blocks, entities)


def _blk(name, body):
    return "0\nBLOCK\n8\n0\n2\n%s\n70\n0\n10\n0\n20\n0\n30\n0\n%s0\nENDBLK\n" % (name, body)


def _ins(name, x=0):
    return "0\nINSERT\n8\n0\n2\n%s\n10\n%s\n20\n0\n30\n0\n" % (name, x)


_LINE = "0\nLINE\n8\n0\n10\n0\n20\n0\n30\n0\n11\n1\n21\n1\n31\n0\n"


def _model(text, enc="utf-8"):
    dr = dwgkit.open_drawing(text.encode(enc))
    return dwgkit.build_pages(dr, "model")[0][1]


class DamagedDxf(unittest.TestCase):
    def _fast(self, text, limit=30):
        import time
        t = time.time()
        sc = _model(text)
        self.assertLess(time.time() - t, limit)
        return sc

    def test_block_that_inserts_itself_twice_stops(self):
        sc = self._fast(_dxf(_ins("A"), _blk("A", _ins("A") + _ins("A", 1) + _LINE)))   # was 2^24 visits
        self.assertTrue(any("only part" in n for n in sc.notes))

    def test_deep_chain_of_block_arrays_stops(self):
        bl = "".join(_blk("B%d" % k, "".join(_ins("B%d" % (k + 1), j) for j in range(20))) for k in range(6))
        self._fast(_dxf(_ins("B0"), bl + _blk("B6", _LINE)))   # was 64 million visits

    def test_huge_and_infinite_angles_do_not_hang(self):
        for ent in ("0\nARC\n8\n0\n10\n0\n20\n0\n30\n0\n40\n1\n50\n1e300\n51\n0\n",
                    "0\nARC\n8\n0\n10\n0\n20\n0\n30\n0\n40\n1\n50\n0\n51\n-inf\n",
                    "0\nELLIPSE\n8\n0\n10\n0\n20\n0\n30\n0\n11\n1\n21\n0\n31\n0\n40\n0.5\n41\n0\n42\n-1e300\n"):
            self._fast(_dxf(ent), 5)

    def test_spline_with_absurd_degree_draws_its_control_polygon(self):
        n = 3000
        ent = "0\nSPLINE\n8\n0\n70\n0\n71\n%d\n" % (n - 1) + "".join(
            "10\n%d\n20\n%d\n30\n0\n" % (k, k % 7) for k in range(n))
        sc = self._fast(_dxf(ent), 5)
        self.assertEqual(len(sc.prims[0][1]), n)

    def test_model_space_viewport_does_not_recurse(self):
        vp = "0\nVIEWPORT\n8\n0\n10\n0\n20\n0\n30\n0\n40\n10\n41\n10\n69\n2\n12\n0\n22\n0\n45\n10\n"
        sc = _model(_dxf(_LINE + vp))
        self.assertEqual([p[0] for p in sc.prims], ["L"])

    def test_dwgcodepage_is_used_for_old_dxf(self):
        text = _dxf("0\nTEXT\n8\n0\n10\n0\n20\n0\n30\n0\n40\n1\n1\n\u041f\u0440\u0438\u0432\u0435\u0442\n",
                    extra_header="9\n$DWGCODEPAGE\n3\nANSI_1251\n")
        sc = _model(text, "cp1251")
        self.assertEqual(sc.prims[0][5], "\u041f\u0440\u0438\u0432\u0435\u0442")

    def test_duplicate_handles_keep_both_objects(self):
        two = ("0\nLINE\n5\nAA\n8\n0\n10\n0\n20\n0\n30\n0\n11\n10\n21\n0\n31\n0\n"
               "0\nLINE\n5\nAA\n8\n0\n10\n0\n20\n5\n30\n0\n11\n10\n21\n5\n31\n0\n")
        self.assertEqual(len(_model(_dxf(two)).prims), 2)

    def test_line_separator_inside_text_is_not_a_new_line(self):
        ent = "0\nTEXT\n8\n0\n10\n0\n20\n0\n30\n0\n40\n1\n1\nA\u20281\n" + _LINE
        self.assertEqual(len(_model(_dxf(ent, ver="AC1032")).prims), 2)

    def test_backward_text_is_mirrored_left_of_its_anchor(self):
        ent = "0\nTEXT\n8\n0\n10\n0\n20\n0\n30\n0\n40\n1\n1\nHELLO\n71\n2\n"
        sc = _model(_dxf(ent))
        t = sc.prims[0]
        self.assertEqual(t[7], 2)                  # ends at its anchor, so it runs to the left
        self.assertAlmostEqual(math.cos(t[4]), 1)  # and stays upright (was turned upside down)

    def test_unicode_escape_in_single_line_text(self):
        sc = _model(_dxf("0\nTEXT\n8\n0\n10\n0\n20\n0\n30\n0\n40\n1\n1\n90\\U+00B0\n"))
        self.assertEqual(sc.prims[0][5], "90\u00b0")

    def test_hatch_line_through_a_notch_vertex(self):
        ring = [(0, 0), (10, 0), (10, 10), (6, 10), (5, 5), (4, 10), (0, 10)]
        segs = scene.hatch_lines([ring], [(0.0, (0.0, 0.0), (0.0, 5.0), [])])
        at5 = sorted((min(a[0], b[0]), max(a[0], b[0])) for a, b in segs if abs(a[1] - 5) < 1e-9)
        self.assertAlmostEqual(sum(b - a for a, b in at5), 10)   # the whole width (was only 0..5)
        self.assertAlmostEqual(at5[0][0], 0)
        at10 = [s for s in segs if abs(s[0][1] - 10) < 1e-9]
        self.assertFalse(any(min(a[0], b[0]) < 5 < max(a[0], b[0]) for a, b in at10))   # not across the opening

    def test_all_gap_hatch_pattern_is_quick(self):
        segs = scene.hatch_lines([[(0, 0), (100, 0), (100, 100), (0, 100)]], [(0.0, (0.0, 0.0), (0.0, 0.002), [-0.001])])
        self.assertIn(segs, ([], None))

    def test_infinite_coordinates_are_left_out_not_written(self):
        blk = _blk("B", "0\nLINE\n8\n0\n10\n1e300\n20\n0\n30\n0\n11\n1\n21\n1\n31\n0\n")
        ins = "0\nINSERT\n8\n0\n2\nB\n10\n0\n20\n0\n30\n0\n41\n1e300\n"   # 1e300 * 1e300 = inf
        sc = _model(_dxf(ins + _LINE, blk))
        self.assertEqual(len(sc.prims), 1)
        self.assertEqual(sc.not_drawn.get("object with impossible coordinates"), 1)

    def test_each_page_gets_its_own_shape_budget(self):
        b = scene.Builder(dwgkit.open_drawing(_dxf(_LINE).encode()))
        b.nprims = scene.MAX_PRIMS + 1
        b.warned.add("limit")
        self.assertEqual(len(b.model().prims), 1)


if __name__ == "__main__":
    unittest.main()
