# Notices

The DWG reader in `skills/dwg-to-pdf-converter/scripts/dwgread.py` is original Python code written by Lorch Labs LLC from the
Open Design Alliance's public "Open Design Specification for .dwg files" and with the MIT-licensed
[ACadSharp](https://github.com/DomCR/ACadSharp) library as a reference for field order. No code from GPL-licensed
projects (such as LibreDWG) is used.

ACadSharp license:

```
MIT License

Copyright (c) 2021 Albert Domenech

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

Test drawings in `tests/fixtures` come from ACadSharp (MIT), cadcraft-sample-dwgs (CC0) and ezdxf (MIT); see
`tests/fixtures/README.md`.

AutoCAD is a registered trademark of Autodesk, Inc. DWG is the native file format of AutoCAD. This project is not
affiliated with or endorsed by Autodesk or the Open Design Alliance.
