"""Turns a job's output files into text for the caller, bounded and without silent loss."""
import codecs


def decodeLeading(data, complete):
  """Decodes data; when not complete, an incomplete UTF-8 sequence at the end is left out. Returns (text, isValid)."""
  decoder = codecs.getincrementaldecoder("utf-8")("strict")
  try:
    return decoder.decode(data, final=complete), True
  except UnicodeDecodeError:
    return data.decode("utf-8", errors="replace"), False


def decodeTrailing(data):
  """Decodes the end of a stream that may start partway through a UTF-8 sequence. Returns (text, isValid)."""
  skip = 0
  while skip < min(3, len(data)) and data[skip] & 0xC0 == 0x80:
    skip += 1
  try:
    return data[skip:].decode("utf-8"), True
  except UnicodeDecodeError:
    return data[skip:].decode("utf-8", errors="replace"), False


def boundedText(readRange, size, limit, complete):
  """Text of a stream of size bytes, at most limit bytes of it: all of it, or its start and end around a marker
  naming how much was left out. readRange(offset, length) returns bytes. Returns (text, isTruncated, isValid)."""
  if size <= limit:
    text, isValid = decodeLeading(readRange(0, size), complete)
    return text, False, isValid
  half = limit // 2
  headText, headValid = decodeLeading(readRange(0, half), False)
  tailText, tailValid = decodeTrailing(readRange(size - half, half))
  marker = f"\n[facet: {size - 2 * half} bytes omitted]\n"
  return headText + marker + tailText, True, headValid and tailValid
