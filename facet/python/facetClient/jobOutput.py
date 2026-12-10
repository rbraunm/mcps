"""Turns a job's output files into bounded text for the caller, saying how much was left out."""
import codecs


def decodeLeading(data, complete):
  """(text, isValid) for data; unless complete, an incomplete UTF-8 sequence at the end is left out."""
  decoder = codecs.getincrementaldecoder("utf-8")("strict")
  try:
    return decoder.decode(data, final=complete), True
  except UnicodeDecodeError:
    return data.decode("utf-8", errors="replace"), False


def decodeTrailing(data, complete):
  """(text, isValid) for the end of a stream that may start partway through a UTF-8 sequence."""
  skip = 0
  while skip < min(3, len(data)) and data[skip] & 0xC0 == 0x80:
    skip += 1
  return decodeLeading(data[skip:], complete)


def representedBytes(text, isValid, rawLength):
  return len(text.encode("utf-8")) if isValid else rawLength


def boundedText(readRange, size, limit, complete):
  """(text, isTruncated, isValid) for a stream of size bytes, at most limit of them, read with readRange."""
  if size <= limit:
    text, isValid = decodeLeading(readRange(0, size), complete)
    return text, False, isValid
  half = limit // 2
  head = readRange(0, half)
  tail = readRange(size - half, half)
  headText, headValid = decodeLeading(head, False)
  tailText, tailValid = decodeTrailing(tail, complete)
  omitted = size - representedBytes(headText, headValid, len(head)) - representedBytes(tailText, tailValid, len(tail))
  return headText + f"\n[facet: {omitted} bytes omitted]\n" + tailText, True, headValid and tailValid
