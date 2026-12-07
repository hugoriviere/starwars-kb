from app.llm.ollama import _strip_reasoning_stream, strip_reasoning


def test_strip_leaked_channel():
    assert strip_reasoning("thought\n<channel|>I have recorded it.") == "I have recorded it."
    assert strip_reasoning("<|channel>thought\nlet me think<channel|>Answer [1].") == "Answer [1]."


def test_plain_answer_untouched():
    for s in ["Luke Skywalker was born on Tatooine [1].", "thoughtful reply", ""]:
        assert strip_reasoning(s) == s


def test_stream_cleaning():
    pieces = ["tho", "ught\n", "<chan", "nel|>", "Han ", "Solo [2]."]
    assert "".join(_strip_reasoning_stream(iter(pieces))) == "Han Solo [2]."
    pieces = ["Han", " Solo", " [2]."]
    assert list(_strip_reasoning_stream(iter(pieces)))[0] == "Han"  # streamé sans attendre
    assert "".join(_strip_reasoning_stream(iter(pieces))) == "Han Solo [2]."
