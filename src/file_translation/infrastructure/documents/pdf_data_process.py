import string
import unicodedata


def _is_text_gibberish(text):
    """
    Helper function to check if a string looks like gibberish.
    Returns True if text contains non-printable characters or is mostly non-alphanumeric.
    """
    if not text:
        return False

    printable_chars = 0
    allowed_punctuation = string.punctuation + " "

    for char in text:
        if not char.isprintable():
            return True  # Non-printable chars are a strong sign of gibberish
        if char.isalnum() or char in allowed_punctuation:
            printable_chars += 1

    if len(text) > 0 and (printable_chars / len(text)) < 0.5:
        return True

    return False


def if_page_needs_ocr(page, drawing_threshold=1000, bad_char_ratio_threshold=0.10):
    page_needs_ocr = False

    # Condition 1: Excessive vector drawings
    drawings = page.get_drawings()
    if len(drawings) > drawing_threshold:
        print(f"Page {page}: Drawing count ({len(drawings)}) exceeds threshold. Recommending OCR.")
        page_needs_ocr = True

    # Condition 2: Strong signals of non-standard text (only check if not already flagged)
    if not page_needs_ocr:
        text_data = page.get_text("dict")
        found_strong_signal = False
        for block in text_data.get("blocks", []):
            if block["type"] == 0:
                for line in block.get("lines", []):
                    for span in line.get("spans", []):
                        span_flags = span.get("flags", 0)

                        if span_flags & (1 << 17):  # PUA flag
                            print(f"Page {page}: PUA flag detected. Recommending OCR.")
                            found_strong_signal = True
                            break

                        if span_flags & (1 << 4):  # Symbolic font flag
                            if _is_text_gibberish(span["text"]):
                                print(
                                    f"Page {page}: Symbolic font with gibberish text detected. Recommending OCR."
                                )
                                found_strong_signal = True
                                break
                    if found_strong_signal:
                        break
            if found_strong_signal:
                break

        if found_strong_signal:
            page_needs_ocr = True

    # Condition 3 (Fallback): Bad character ratio check (only check if not already flagged)
    if not page_needs_ocr:
        plain_text = page.get_text("text")
        if plain_text:
            total_chars = 0
            bad_chars = 0

            for char in plain_text:
                if not char.isspace():
                    total_chars += 1
                    category = unicodedata.category(char)
                    if char == "\ufffd" or category in ("Co", "Cn"):
                        bad_chars += 1

            if total_chars > 0 and (bad_chars / total_chars) > bad_char_ratio_threshold:
                print(
                    f"Page {page}: Bad character ratio high ({(bad_chars / total_chars):.2%}). Recommending OCR."
                )
                page_needs_ocr = True

    return page_needs_ocr
