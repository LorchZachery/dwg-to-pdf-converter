"""Shared drawing model for DWG and DXF input (standard library only)."""


class Layer:
    def __init__(self, handle=0):
        self.handle = handle
        self.name = "0"
        self.color = 7
        self.on = True
        self.frozen = False
        self.locked = False
        self.plot = True
        self.lineweight = -3
        self.ltype = None


class TextStyle:
    def __init__(self, handle=0):
        self.handle = handle
        self.name = "Standard"
        self.height = 0.0
        self.width = 1.0
        self.oblique = 0.0
        self.font = ""
        self.bigfont = ""
        self.shape = False


class LineType:
    def __init__(self, handle=0):
        self.handle = handle
        self.name = "Continuous"
        self.desc = ""
        self.length = 0.0
        self.dashes = []


class Block:
    def __init__(self, handle=0):
        self.handle = handle
        self.name = ""
        self.base = (0.0, 0.0, 0.0)
        self.anonymous = False
        self.xref = False
        self.overlay = False
        self.xref_path = ""
        self.description = ""
        self.begin = None
        self.first = None
        self.last = None
        self.owned = []
        self.layout = None
        self.units = 0
        self.entities = []


class Layout:
    def __init__(self, handle=0):
        self.handle = handle
        self.name = ""
        self.tab = 0
        self.block = None
        self.paper_w = 0.0
        self.paper_h = 0.0
        self.paper_name = ""
        self.paper_units = 1
        self.rotation = 0
        self.limmin = (0.0, 0.0)
        self.limmax = (0.0, 0.0)
        self.extmin = (0.0, 0.0, 0.0)
        self.extmax = (0.0, 0.0, 0.0)
        self.margins = (0.0, 0.0, 0.0, 0.0)
        self.plot_origin = (0.0, 0.0)
        self.page = ""
        self.scale_num = 1.0
        self.scale_den = 1.0
        self.plot_type = 0
        self.window = (0.0, 0.0, 0.0, 0.0)


class Entity:
    """A drawing entity. Geometry fields depend on kind; see the readers."""

    def __init__(self, kind, handle=0):
        self.kind = kind
        self.handle = handle
        self.owner = None
        self.space = 2
        self.layer = None
        self.color = 256
        self.ltype = None
        self.ltflags = 0
        self.ltscale = 1.0
        self.lineweight = -1
        self.invisible = False
        self.transparency = 0.0
        self.normal = (0.0, 0.0, 1.0)
        self.children = []

    def __repr__(self):
        return "<%s %x>" % (self.kind, self.handle)


DRAWN = {"LINE", "CIRCLE", "ARC", "POINT", "ELLIPSE", "SOLID", "TRACE", "3DFACE", "LWPOLYLINE", "POLYLINE",
         "POLYLINE3D", "PFACE", "MESH", "TEXT", "MTEXT", "ATTDEF", "INSERT", "DIMENSION", "SPLINE", "HATCH",
         "LEADER", "VIEWPORT", "RAY", "XLINE", "MLINE", "WIPEOUT", "IMAGE"}


class Drawing:
    def __init__(self):
        self.source_format = ""
        self.version = ""
        self.release = ""
        self.codepage = "cp1252"
        self.measurement = ""
        self.insunits = 0
        self.layers = {}
        self.styles = {}
        self.ltypes = {}
        self.blocks = {}
        self.layouts = {}
        self.entities = {}
        self.model_space = None
        self.paper_space = None
        self.notes = []
        self.skipped = {}
        self.read_errors = 0
        self.preview = None
        self.header = {}
        self.ltscale = 1.0

    def add_entity(self, e):
        self.entities[e.handle] = e

    # -------------------------------------------------------------- lookups
    def layer_of(self, e):
        return self.layers.get(e.layer) or self._layer0()

    def _layer0(self):
        for lay in self.layers.values():
            if lay.name == "0":
                return lay
        lay = Layer(-1)
        self.layers[-1] = lay
        return lay

    def block_by_name(self, name):
        n = name.upper()
        for b in self.blocks.values():
            if b.name.upper() == n:
                return b
        return None

    def model_block(self):
        b = self.blocks.get(self.model_space)
        return b or self.block_by_name("*MODEL_SPACE")

    def paper_block(self):
        b = self.blocks.get(self.paper_space)
        return b or self.block_by_name("*PAPER_SPACE")

    def layout_list(self):
        """Paper-space layouts in tab order (model layout excluded), each with its block."""
        out = []
        model = self.model_block()
        for lay in self.layouts.values():
            b = self.blocks.get(lay.block)
            if b is None or (model is not None and b is model):
                continue
            if lay.name.upper() == "MODEL":
                continue
            out.append((lay, b))
        out.sort(key=lambda t: (t[0].tab, t[0].name))
        return out

    # -------------------------------------------------------------- assemble
    def finish(self):
        ents = self.entities
        model = self.model_block()
        paper = self.paper_block()
        # Full block names live on the BLOCK entity.
        for b in self.blocks.values():
            be = ents.get(b.begin)
            if be is not None and getattr(be, "name", ""):
                b.name = be.name
        if model is None:
            model = self.block_by_name("*MODEL_SPACE")
        claimed = set()
        # Children of polylines and inserts.
        by_owner = {}
        for e in ents.values():
            if e.space == 0 and e.owner is not None:
                by_owner.setdefault(e.owner, []).append(e)
        for e in ents.values():
            if e.kind in ("POLYLINE", "POLYLINE3D", "PFACE", "MESH", "INSERT"):
                kids = [ents[h] for h in (e.children or []) if h in ents]
                if not kids:
                    kids = sorted(by_owner.get(e.handle, []), key=lambda x: x.handle)
                want = "VERTEX" if e.kind != "INSERT" else "ATTRIB"
                e.children = [k for k in kids if k.kind == want]
                for k in e.children:
                    claimed.add(k.handle)
        for b in self.blocks.values():
            b.entities = []
        order = {}
        for b in self.blocks.values():
            for i, h in enumerate(b.owned or []):
                order[h] = (b.handle, i)
        for e in sorted(ents.values(), key=lambda x: order.get(x.handle, (0, x.handle))[1]
                        if x.handle in order else x.handle):
            if e.handle in claimed or e.kind in ("BLOCK", "ENDBLK", "SEQEND", "VERTEX", "ATTRIB"):
                continue
            if e.space == 2:
                tgt = model
            elif e.space == 1:
                tgt = paper
            else:
                tgt = self.blocks.get(e.owner)
            if tgt is None and e.handle in order:
                tgt = self.blocks.get(order[e.handle][0])
            if tgt is not None:
                tgt.entities.append(e)
        if self.ltscale <= 0:
            self.ltscale = 1.0

    # -------------------------------------------------------------- stats
    def counts(self, block):
        c = {}
        for e in block.entities:
            c[e.kind] = c.get(e.kind, 0) + 1
        return c
