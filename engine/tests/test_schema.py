import pytest
from pydantic import ValidationError

from revcad_engine.schema import LLMResponse, PartSpec, State


def test_spec_valid():
    spec = PartSpec(
        template="spacer",
        params={"outer_diameter_mm": 12, "inner_diameter_mm": 6, "length_mm": 10},
        assumptions=["проставка под винт M6"],
    )
    assert spec.units == "mm"
    assert spec.spec_version == "1.0"


def test_spec_rejects_string_param():
    with pytest.raises(ValidationError):
        PartSpec(template="spacer", params={"outer_diameter_mm": "12mm"})


def test_spec_rejects_nan():
    with pytest.raises(ValidationError):
        PartSpec(template="spacer", params={"outer_diameter_mm": float("nan")})


def test_spec_rejects_inf():
    with pytest.raises(ValidationError):
        PartSpec(template="spacer", params={"length_mm": float("inf")})


def test_spec_rejects_extra_field():
    with pytest.raises(ValidationError):
        PartSpec(template="spacer", params={}, note="nope")


def test_llm_response_ask_ok():
    r = LLMResponse(action="ask", message="Какой наружный диаметр в мм?")
    assert r.spec is None
    assert r.template is None


def test_llm_response_ask_with_template_ok():
    r = LLMResponse(
        action="ask", message="Какой наружный диаметр в мм?", template=" bushing "
    )
    assert r.template == "bushing"
    assert r.spec is None


def test_llm_response_ask_with_spec_is_invalid():
    spec = PartSpec(template="spacer", params={"outer_diameter_mm": 12})
    with pytest.raises(ValidationError):
        LLMResponse(action="ask", message="?", spec=spec)


def test_llm_response_build_requires_spec():
    with pytest.raises(ValidationError):
        LLMResponse(action="build", message="Готово")


def test_llm_response_extra_field_forbidden():
    with pytest.raises(ValidationError):
        LLMResponse(action="ask", message="?", foo=1)  # type: ignore[call-arg]


def test_llm_response_empty_message_forbidden():
    with pytest.raises(ValidationError):
        LLMResponse(action="ask", message="   ")


def test_llm_response_research_ok():
    r = LLMResponse(
        action="research",
        message="Уточню размеры подшипника 608",
        query=" 608 bearing dimensions bore outer width ",
        template="bushing",
    )
    assert r.action == "research"
    assert r.query == "608 bearing dimensions bore outer width"
    assert r.spec is None


def test_llm_response_research_requires_query():
    with pytest.raises(ValidationError):
        LLMResponse(action="research", message="Поищу")
    with pytest.raises(ValidationError):
        LLMResponse(action="research", message="Поищу", query="   ")


def test_llm_response_research_forbids_spec():
    spec = PartSpec(template="spacer", params={"outer_diameter_mm": 12})
    with pytest.raises(ValidationError):
        LLMResponse(action="research", message="Поищу", query="608", spec=spec)


def test_llm_response_query_only_for_research():
    with pytest.raises(ValidationError):
        LLMResponse(action="ask", message="Какой диаметр?", query="608 bearing")


def test_state_defaults():
    s = State(session_id="abc")
    assert s.revcad == "1.0"
    assert s.status == "asking"
    assert s.error is None
