import fitz
import pytest
from file_translation.infrastructure.documents.pdf_editor import _save_pdf_with_optional_font_subset


def test_direct_descendant_font_dictionary():
    with fitz.open() as doc:
        page = doc.new_page()
        page.insert_font(fontname='embedded', fontbuffer=fitz.Font('cjk').buffer)
        page.insert_text((72, 72), '你好', fontname='embedded')
        font_xref = page.get_fonts()[0][0]
        kind, value = doc.xref_get_key(font_xref, 'DescendantFonts')
        descendant_xref = int(value[1:-1].replace('0 R', ''))
        doc.xref_set_key(font_xref, 'DescendantFonts', '[' + doc.xref_object(descendant_xref) + ']')
        with pytest.raises(ValueError, match='invalid literal for int'):
            doc.subset_fonts(fallback=True)
        output = _save_pdf_with_optional_font_subset(doc)
    with fitz.open(stream=output, filetype='pdf') as restored:
        assert '你好' in restored[0].get_text()
        assert restored[0].get_pixmap().width > 0


def test_failed_subsetter_cannot_mutate_output(monkeypatch):
    def broken_subset(self, **kwargs):
        self.delete_page(0)
        raise ValueError('invalid font')
    with fitz.open() as doc:
        doc.new_page().insert_text((72, 72), 'Translated content')
        monkeypatch.setattr(fitz.Document, 'subset_fonts', broken_subset)
        output = _save_pdf_with_optional_font_subset(doc)
        assert doc.page_count == 1
    with fitz.open(stream=output, filetype='pdf') as restored:
        assert 'Translated content' in restored[0].get_text()


def test_normal_pdf_save():
    with fitz.open() as doc:
        doc.new_page().insert_text((72, 72), 'Hello')
        output = _save_pdf_with_optional_font_subset(doc)
    with fitz.open(stream=output, filetype='pdf') as restored:
        assert 'Hello' in restored[0].get_text()
