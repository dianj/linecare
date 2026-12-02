"""Cut a streamed reply into sentences as the text arrives, so each one can be spoken while the rest is generated."""
import re

MIN_CHARS = 10   # "Hi." or a list number alone would be a choppy clip of its own: they wait for the next sentence
# A sentence ends at . ! ? or … (closing quotes/brackets included) followed by white space, or at a line break.
BOUNDARY = re.compile(r"[.!?…]+[\"'”»)\]]*(?=\s)|\n")
# Words that end in a dot without ending the sentence: "e.g.", "т.е.", "Mr.", "ул.", a single initial.
ABBREVIATION = re.compile(r"(?:\b[^\W\d_]\.){2,}$|\b(?:mr|mrs|ms|dr|st|no|vs|etc|approx|ул|бул|гр|напр|вкл|тел|"
                          r"г-н|г-жа|д-р|мин|ч)\.$|(?:^|\s)[^\W\d_]\.$", re.I)


class SentenceStream:
    """feed() text pieces, get back the sentences they completed; flush() returns what is left at the end."""

    def __init__(self):
        self.buffer = ""

    def feed(self, piece: str) -> list[str]:
        self.buffer += piece
        sentences, start = [], 0
        for match in BOUNDARY.finditer(self.buffer):
            sentence = self.buffer[start:match.end()].strip()
            if len(sentence) < MIN_CHARS or (match.group() != "\n" and ABBREVIATION.search(sentence)):
                continue
            sentences.append(sentence)
            start = match.end()
        self.buffer = self.buffer[start:]
        return sentences

    def flush(self) -> str:
        rest, self.buffer = self.buffer.strip(), ""
        return rest


def split_sentences(text: str) -> list[str]:
    """A whole text as the sentences a stream would give."""
    stream = SentenceStream()
    sentences = stream.feed(text)
    rest = stream.flush()
    return sentences + ([rest] if rest else [])
