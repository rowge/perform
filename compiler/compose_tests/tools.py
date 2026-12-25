from .common import expect, hello_pdf, note_skip, was_skipped


def documents(folder):
        fails = 0
        # One PDF page draws the word Hello. The step is last, so the
        # screen is that word, a blank line, a form feed, and a line break.
        (folder / "page.pdf").write_bytes(hello_pdf())
        fails += expect(
            folder, "pdf-example",
            """read the text of a PDF
  "page.pdf"
""",
            b"Hello\n\n\f\n",
            b"",
            0,
            needs="pdftotext",
        )
        # The read is not last. The pages are the first page only.
        # The screen is the kept text.
        fails += expect(
            folder, "pdf-kept",
            """read the text of a PDF
  "page.pdf"
  "1"
  "1"
hand back a result
  last
""",
            b"Hello\n\n\f\n",
            b"",
            0,
            needs="pdftotext",
        )
        fails += expect(
            folder, "pdf-missing",
            """read the text of a PDF
  "missing.pdf"
""",
            b"",
            b"read the text of a PDF could not read missing.pdf\n",
            1,
            needs="pdftotext",
        )
        # The resize example. The picture is missing, so no new file is written.
        # Without magick the same words are written, so the run would pass
        # without doing the step. A missing magick is a skip.
        fails += expect(
            folder, "image-missing",
            """resize an image
  "missing.ppm"
  "out.ppm"
  "8"
  "8"
""",
            b"",
            b"resize an image could not read missing.ppm\n",
            1,
            needs="magick",
        )
        if was_skipped("image-missing"):
            note_skip("image-missing file", "magick")
        elif (folder / "out.ppm").exists():
            print("FAIL image-missing file")
            fails += 1
        else:
            print("ok  image-missing file")
        return fails
