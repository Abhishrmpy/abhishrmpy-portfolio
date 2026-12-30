from __future__ import annotations

import json
from typing import Any

from playwright.sync_api import Page, expect

IDLE_NOTE = "Answers are grounded in Abhishek's portfolio knowledge. Verify important details."

VOICE_MOCK_SCRIPT = """
(() => {
  class FakeSpeechRecognition {
    constructor() {
      this.lang = "";
      this.continuous = false;
      this.interimResults = false;
      this.maxAlternatives = 1;
      this.onstart = null;
      this.onresult = null;
      this.onspeechstart = null;
      this.onspeechend = null;
      this.onsoundstart = null;
      this.onsoundend = null;
      this.onnomatch = null;
      this.onerror = null;
      this.onend = null;
      this.started = false;
      this.stopCalls = 0;
      this.abortCalls = 0;
      window.__voiceInstances = window.__voiceInstances || [];
      window.__voiceInstances.push(this);
    }
    start() {
      this.started = true;
      window.__voiceStartCalls = (window.__voiceStartCalls || 0) + 1;
    }
    stop() {
      this.stopCalls += 1;
    }
    abort() {
      this.abortCalls += 1;
    }
  }
  window.SpeechRecognition = FakeSpeechRecognition;
  window.webkitSpeechRecognition = FakeSpeechRecognition;
  window.__voiceMock = {
    current() {
      const list = window.__voiceInstances || [];
      return list[list.length - 1] || null;
    },
    emitStart() {
      const rec = this.current();
      if (rec && typeof rec.onstart === "function") rec.onstart({});
    },
    emitSpeechStart() {
      const rec = this.current();
      if (rec && typeof rec.onspeechstart === "function") rec.onspeechstart({});
    },
    emitSpeechEnd() {
      const rec = this.current();
      if (rec && typeof rec.onspeechend === "function") rec.onspeechend({});
    },
    emitResult(entries) {
      const rec = this.current();
      if (!rec || typeof rec.onresult !== "function") return;
      const results = entries.map((entry) => {
        const result = [{ transcript: entry.text, confidence: 0.9 }];
        result.isFinal = Boolean(entry.final);
        return result;
      });
      rec.onresult({ resultIndex: 0, results });
    },
    emitError(code) {
      const rec = this.current();
      if (rec && typeof rec.onerror === "function") rec.onerror({ error: code });
    },
    emitEnd() {
      const rec = this.current();
      if (rec && typeof rec.onend === "function") rec.onend({});
    },
  };
})();
"""

NO_VOICE_SCRIPT = """
Object.defineProperty(window, "SpeechRecognition", { value: undefined, configurable: true });
Object.defineProperty(window, "webkitSpeechRecognition", { value: undefined, configurable: true });
"""


def _message_payloads(provider: Any) -> list[list[dict[str, str]]]:
    return provider.requests


def test_suggestion_streams_response_persists_and_clears(provider: Any, page: Page, base_url: str) -> None:
    provider.enqueue(tokens=["**Projects**", " include ", "InternSetu."], delay=0.02)
    page.goto(f"{base_url}/chat")
    stage = page.locator("[data-ai-root]")

    expect(page.locator("[data-conversation]")).to_be_hidden()
    expect(page.locator("[data-clear-chat]")).to_be_disabled()

    page.locator('[data-suggestion="Explore your projects"]').click()
    expect(page.locator(".ai-message")).to_have_count(2)
    assistant = page.locator(".ai-message--assistant")
    expect(assistant).to_have_attribute("data-status", "complete")
    bubble = assistant.locator(".ai-message-bubble")
    expect(bubble).to_contain_text("Projects include InternSetu.")
    expect(bubble.locator("strong")).to_have_text("Projects")
    expect(page.locator(".ai-message--user .ai-message-bubble")).to_have_text("Explore your projects")
    expect(page.locator("[data-ai-input]")).to_have_value("")
    expect(page.locator("[data-clear-chat]")).to_be_enabled()
    expect(stage).to_have_attribute("data-ai-state", "idle")
    expect(page.locator(".ai-pending")).to_have_text(IDLE_NOTE)

    first_request = _message_payloads(provider)[0]
    assert first_request[-1] == {"role": "user", "content": "Explore your projects"}
    assert first_request[1:-1] == []

    stored = page.evaluate("JSON.parse(sessionStorage.getItem('abhi-ai-chat-v1'))")
    assert stored["version"] == 1
    assert [message["role"] for message in stored["messages"]] == ["user", "assistant"]
    assert sum(len(message["content"]) for message in stored["messages"]) <= 8000

    page.reload()
    expect(page.locator(".ai-message")).to_have_count(2)
    expect(page.locator(".ai-message--assistant .ai-message-bubble")).to_contain_text(
        "Projects include InternSetu."
    )
    expect(page.locator("[data-conversation]")).to_be_visible()
    expect(page.locator("[data-clear-chat]")).to_be_enabled()

    provider.enqueue(tokens=["A focused answer on skills."])
    input_box = page.locator("[data-ai-input]")
    input_box.fill("And your skills?")
    input_box.press("Enter")
    expect(page.locator(".ai-message")).to_have_count(4)
    expect(page.locator(".ai-message--assistant").last).to_have_attribute("data-status", "complete")
    expect(page.locator(".ai-message--assistant").last.locator(".ai-message-bubble")).to_contain_text(
        "A focused answer on skills."
    )

    second_request = _message_payloads(provider)[1]
    assert second_request[-1] == {"role": "user", "content": "And your skills?"}
    assert second_request[1:-1] == [
        {"role": "user", "content": "Explore your projects"},
        {"role": "assistant", "content": "**Projects** include InternSetu."},
    ]

    page.locator("[data-clear-chat]").click()
    expect(page.locator(".ai-message")).to_have_count(0)
    expect(page.locator("[data-conversation]")).to_be_hidden()
    expect(page.locator("[data-clear-chat]")).to_be_disabled()
    expect(stage).to_have_attribute("data-ai-state", "idle")
    assert page.evaluate("sessionStorage.getItem('abhi-ai-chat-v1')") is None


def test_streaming_can_be_stopped_and_regenerated(provider: Any, page: Page, base_url: str) -> None:
    provider.enqueue(
        tokens=["First token ", "Second token ", "Third token"],
        initial_delay=0.3,
        delay=0.6,
    )
    page.goto(f"{base_url}/chat")
    stage = page.locator("[data-ai-root]")
    input_box = page.locator("[data-ai-input]")
    send_button = page.locator(".ai-send")
    stop_button = page.locator("[data-stop]")

    input_box.fill("Walk me through the long answer")
    input_box.press("Enter")
    expect(stage).to_have_attribute("data-ai-state", "thinking")
    expect(stop_button).to_be_visible()
    expect(send_button).to_be_disabled()
    expect(page.locator("[data-conversation]")).to_have_attribute("aria-busy", "true")

    expect(stage).to_have_attribute("data-ai-state", "streaming")
    assistant = page.locator(".ai-message--assistant")
    bubble = assistant.locator(".ai-message-bubble")
    expect(bubble).to_contain_text("First token")
    expect(assistant.locator(".ai-message-status")).to_have_text("Streaming…")

    stop_button.click()
    expect(stop_button).to_be_hidden()
    expect(stage).to_have_attribute("data-ai-state", "idle")
    expect(send_button).to_be_enabled()
    expect(page.locator("[data-conversation]")).to_have_attribute("aria-busy", "false")
    expect(assistant).to_have_attribute("data-status", "stopped")
    expect(assistant.locator(".ai-message-status")).to_have_text("Stopped")
    expect(page.locator(".ai-pending")).to_contain_text("Generation stopped")
    expect(page.locator('[data-message-action="regenerate"]')).to_be_visible()

    stopped_text = bubble.inner_text()
    page.wait_for_timeout(700)
    assert bubble.inner_text() == stopped_text

    provider.enqueue(tokens=["Regenerated answer."])
    page.locator('[data-message-action="regenerate"]').click()
    expect(page.locator(".ai-message")).to_have_count(2)
    expect(page.locator(".ai-message--assistant")).to_have_attribute("data-status", "complete")
    expect(page.locator(".ai-message--assistant .ai-message-bubble")).to_have_text("Regenerated answer.")
    expect(stage).to_have_attribute("data-ai-state", "idle")

    requests = _message_payloads(provider)
    assert requests[0][-1] == {"role": "user", "content": "Walk me through the long answer"}
    assert requests[1][-1] == {"role": "user", "content": "Walk me through the long answer"}
    assert requests[1][1:-1] == []


def test_clear_during_streaming_aborts_and_resets(provider: Any, page: Page, base_url: str) -> None:
    provider.enqueue(
        tokens=["Slow token ", "Never shown"],
        initial_delay=0.05,
        delay=0.5,
    )
    page.goto(f"{base_url}/chat")
    stage = page.locator("[data-ai-root]")
    input_box = page.locator("[data-ai-input]")
    input_box.fill("Start a slow answer")
    input_box.press("Enter")
    expect(page.locator(".ai-message--assistant")).to_have_attribute("data-status", "streaming")
    expect(stage).to_have_attribute("data-ai-state", "streaming")

    page.locator("[data-clear-chat]").click()
    expect(page.locator(".ai-message")).to_have_count(0)
    expect(page.locator("[data-conversation]")).to_be_hidden()
    expect(page.locator("[data-clear-chat]")).to_be_disabled()
    expect(page.locator("[data-stop]")).to_be_hidden()
    expect(page.locator(".ai-send")).to_be_enabled()
    expect(stage).to_have_attribute("data-ai-state", "idle")
    expect(page.locator(".ai-pending")).to_have_text(IDLE_NOTE)
    assert page.evaluate("sessionStorage.getItem('abhi-ai-chat-v1')") is None

    page.wait_for_timeout(800)
    expect(page.locator(".ai-message")).to_have_count(0)
    expect(page.locator("[data-conversation]")).to_be_hidden()
    assert page.evaluate("sessionStorage.getItem('abhi-ai-chat-v1')") is None


def test_error_state_retry_and_regenerate(provider: Any, page: Page, base_url: str) -> None:
    provider.enqueue(
        tokens=["Partial error response "],
        error={"message": "Mock provider failure.", "retryable": True},
        error_delay=0.05,
    )
    page.goto(f"{base_url}/chat")
    stage = page.locator("[data-ai-root]")
    input_box = page.locator("[data-ai-input]")

    input_box.fill("Tell me about your projects")
    input_box.press("Enter")
    assistant = page.locator(".ai-message--assistant")
    expect(assistant).to_have_attribute("data-status", "error")
    expect(stage).to_have_attribute("data-ai-state", "error")
    expect(page.locator(".ai-pending")).to_contain_text("Mock provider failure.")
    assert "is-notice" in (page.locator(".ai-pending").get_attribute("class") or "")
    expect(assistant.locator(".ai-message-bubble")).to_contain_text("Partial error response")
    expect(assistant.locator(".ai-message-bubble")).to_contain_text("Mock provider failure.")
    retry_button = page.locator('[data-message-action="retry"]')
    expect(retry_button).to_be_visible()

    provider.enqueue(tokens=["Recovered ", "answer."])
    retry_button.click()
    expect(page.locator(".ai-message")).to_have_count(2)
    expect(assistant).to_have_attribute("data-status", "complete")
    expect(assistant.locator(".ai-message-bubble")).to_have_text("Recovered answer.")
    expect(stage).to_have_attribute("data-ai-state", "idle")
    expect(page.locator(".ai-pending")).to_have_text(IDLE_NOTE)

    requests = _message_payloads(provider)
    assert requests[1][-1] == {"role": "user", "content": "Tell me about your projects"}
    assert requests[1][1:-1] == []

    provider.enqueue(tokens=["Regenerated recovered answer."])
    page.locator('[data-message-action="regenerate"]').click()
    expect(assistant).to_have_attribute("data-status", "complete")
    expect(assistant.locator(".ai-message-bubble")).to_have_text("Regenerated recovered answer.")
    expect(page.locator(".ai-message")).to_have_count(2)

    requests = _message_payloads(provider)
    assert requests[2][-1] == {"role": "user", "content": "Tell me about your projects"}
    assert requests[2][1:-1] == []
    stored = json.loads(page.evaluate("sessionStorage.getItem('abhi-ai-chat-v1')"))
    assert [message["role"] for message in stored["messages"]] == ["user", "assistant"]
    assert stored["messages"][1]["content"] == "Regenerated recovered answer."


def test_rate_limit_error_shows_actual_retry_duration(page: Page, base_url: str) -> None:
    def fulfill_rate_limit(route: Any) -> None:
        route.fulfill(
            status=429,
            headers={"Content-Type": "application/json", "Retry-After": "78581"},
            body=json.dumps(
                {
                    "error": {
                        "code": "rate_limited",
                        "message": "Too many requests. Please try again shortly.",
                        "retryable": True,
                    }
                }
            ),
        )

    page.route("**/api/chat", fulfill_rate_limit)
    page.goto(f"{base_url}/chat")
    page.locator("[data-ai-input]").fill("Hello")
    page.locator("[data-ai-input]").press("Enter")

    expected = "Too many requests. Please try again in 21 hours 49 minutes 41 seconds."
    assistant = page.locator(".ai-message--assistant")
    expect(assistant).to_have_attribute("data-status", "error")
    expect(assistant.locator(".ai-message-error")).to_have_text(expected)
    expect(page.locator(".ai-pending")).to_have_text(expected)


def test_markdown_renders_safely_without_raw_html(provider: Any, page: Page, base_url: str) -> None:
    chunks = [
        "## Summary\n\n",
        "**Bold** and `inline`\n\n",
        "- One\n- Two\n\n",
        '```python\nprint("<tag>")\n```\n\n',
        "[GitHub](https://github.com/Abhishrmpy) ",
        "[Fake LeetCode](https://leetcode.com/u/not-verified/) ",
        "abhishrmpy127@gmail.com\n\n",
        "[bad](javascript:alert(1))\n\n",
        '<img src=x onerror="window.__xss=1">\n\n',
        "<script>window.__xss=1</script>",
    ]
    provider.enqueue(tokens=chunks, delay=0.01)
    page.goto(f"{base_url}/chat")
    page.locator("[data-ai-input]").fill("Show me a formatted answer")
    page.locator("[data-ai-input]").press("Enter")

    assistant = page.locator(".ai-message--assistant")
    expect(assistant).to_have_attribute("data-status", "complete")
    bubble = assistant.locator(".ai-message-bubble")

    expect(bubble.locator("h3")).to_have_text("Summary")
    expect(bubble.locator("strong")).to_have_text("Bold")
    expect(bubble.locator(".ai-inline-code")).to_have_text("inline")
    expect(bubble.locator("ul li")).to_have_count(2)
    expect(bubble.locator("ul li").nth(0)).to_have_text("One")
    expect(bubble.locator("ul li").nth(1)).to_have_text("Two")
    expect(bubble.locator(".ai-code-head")).to_have_text("python")
    expect(bubble.locator(".ai-code-block code")).to_have_text('print("<tag>")')
    expect(bubble.locator("a.ai-link")).to_have_count(2)
    link = bubble.locator("a.ai-link").nth(0)
    expect(link).to_have_text("GitHub")
    expect(link).to_have_attribute("href", "https://github.com/Abhishrmpy")
    expect(link).to_have_attribute("target", "_blank")
    expect(link).to_have_attribute("rel", "noopener noreferrer")
    email_link = bubble.locator("a.ai-link").nth(1)
    expect(email_link).to_have_text("abhishrmpy127@gmail.com")
    expect(email_link).to_have_attribute("href", "mailto:abhishrmpy127@gmail.com")
    expect(email_link).not_to_have_attribute("target", "_blank")
    expect(bubble.locator('a[href*="not-verified"]')).to_have_count(0)
    expect(bubble).to_contain_text("Fake LeetCode")
    expect(bubble.locator('a[href^="javascript"]')).to_have_count(0)
    expect(bubble.locator("img")).to_have_count(0)
    expect(bubble.locator("script")).to_have_count(0)
    assert page.evaluate("typeof window.__xss") == "undefined"
    bubble_text = bubble.text_content() or ""
    assert "<img src=x onerror=" in bubble_text
    assert "<script>window.__xss=1</script>" in bubble_text


def test_length_truncation_is_reported_instead_of_marked_complete(
    provider: Any, page: Page, base_url: str
) -> None:
    provider.enqueue(tokens=["Partial answer before the cut"], finish_reason="length")
    page.goto(f"{base_url}/chat")
    page.locator("[data-ai-input]").fill("What are your skills?")
    page.locator("[data-ai-input]").press("Enter")

    assistant = page.locator(".ai-message--assistant")
    expect(assistant).to_have_attribute("data-status", "error")
    expect(assistant.locator(".ai-message-error")).to_have_text(
        "The response reached the output limit before it finished. "
        "Please try again or ask a more specific question."
    )
    expect(assistant.locator(".ai-message-bubble")).to_contain_text("Partial answer before the cut")
    expect(assistant.locator('[data-message-action="retry"]')).to_be_visible()


def test_conversation_storage_and_request_history_are_bounded(
    provider: Any, page: Page, base_url: str
) -> None:
    page.goto(f"{base_url}/chat")
    page.evaluate(
        """() => {
            const messages = [];
            for (let index = 0; index < 12; index += 1) {
                messages.push({
                    role: index % 2 === 0 ? "user" : "assistant",
                    content: "x".repeat(800),
                });
            }
            sessionStorage.setItem("abhi-ai-chat-v1", JSON.stringify({ version: 1, messages }));
        }"""
    )
    page.reload()
    expect(page.locator(".ai-message")).to_have_count(10)
    expect(page.locator("[data-conversation]")).to_be_visible()

    stored = page.evaluate("JSON.parse(sessionStorage.getItem('abhi-ai-chat-v1'))")
    assert len(stored["messages"]) == 10
    assert sum(len(message["content"]) for message in stored["messages"]) == 8000
    assert [message["role"] for message in stored["messages"][:2]] == ["user", "assistant"]

    provider.enqueue(tokens=["Fresh reply."])
    input_box = page.locator("[data-ai-input]")
    input_box.fill("Fresh question")
    input_box.press("Enter")
    expect(page.locator(".ai-message")).to_have_count(12)
    expect(page.locator(".ai-message--assistant").last).to_have_attribute("data-status", "complete")

    request = _message_payloads(provider)[0]
    history = request[1:-1]
    assert len(history) <= 12
    assert sum(len(message["content"]) for message in history) <= 8000
    assert [message["role"] for message in history[:2]] == ["user", "assistant"]
    assert request[-1] == {"role": "user", "content": "Fresh question"}

    stored = page.evaluate("JSON.parse(sessionStorage.getItem('abhi-ai-chat-v1'))")
    assert len(stored["messages"]) <= 12
    assert len(stored["messages"]) % 2 == 0
    assert sum(len(message["content"]) for message in stored["messages"]) <= 8000
    assert [message["role"] for message in stored["messages"][:2]] == ["user", "assistant"]
    assert stored["messages"][-1] == {"role": "assistant", "content": "Fresh reply."}


def test_keyboard_and_mobile_layout_are_accessible(provider: Any, page: Page, base_url: str) -> None:
    page.goto(f"{base_url}/chat")
    input_box = page.locator("[data-ai-input]")

    input_box.click()
    input_box.type("First line")
    input_box.press("Shift+Enter")
    input_box.type("Second line")
    assert "\n" in input_box.input_value()
    assert provider.requests == []

    provider.enqueue(tokens=["Keyboard reply."])
    input_box.press("Enter")
    expect(page.locator(".ai-message")).to_have_count(2)
    expect(page.locator(".ai-message--assistant")).to_have_attribute("data-status", "complete")
    expect(page.locator(".ai-message--user .ai-message-bubble")).to_contain_text("First line")
    expect(page.locator(".ai-message--user .ai-message-bubble")).to_contain_text("Second line")
    assert provider.requests[0][-1] == {"role": "user", "content": "First line\nSecond line"}
    expect(page.locator("[data-ai-input]")).to_have_value("")
    expect(page.locator(".ai-send")).to_be_enabled()
    expect(page.locator("[data-stop]")).to_be_hidden()
    assert page.locator("[data-messages]").get_attribute("role") == "log"
    assert page.locator("[data-conversation]").get_attribute("role") == "region"
    assert page.locator(".ai-send").get_attribute("aria-label") == "Send message"
    assert page.locator("[data-stop]").get_attribute("aria-label") == "Stop generating"
    assert page.locator("[data-clear-chat]").get_attribute("aria-label") == "Clear conversation"

    page.set_viewport_size({"width": 390, "height": 844})
    page.wait_for_timeout(150)
    overflow = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
    assert overflow <= 1

    dock_box = page.locator(".ai-dock").bounding_box()
    assert dock_box is not None
    assert dock_box["x"] >= -1
    assert dock_box["x"] + dock_box["width"] <= 391

    for selector in (".ai-send", ".ai-mic", "[data-clear-chat]"):
        box = page.locator(selector).bounding_box()
        assert box is not None
        assert box["width"] >= 34
        assert box["height"] >= 34
        assert box["x"] >= -1
        assert box["x"] + box["width"] <= 391


def test_voice_input_transcribes_edits_sends_and_drives_glyph(
    provider: Any, page: Page, base_url: str
) -> None:
    page.add_init_script(VOICE_MOCK_SCRIPT)
    page.goto(f"{base_url}/chat")
    stage = page.locator("[data-ai-root]")
    input_box = page.locator("[data-ai-input]")
    mic_button = page.locator("[data-mic]")
    disclosure = page.locator("#ai-voice-disclosure")

    expect(disclosure).to_be_visible()
    expect(disclosure).to_contain_text("does not record or store audio")
    expect(mic_button).to_have_attribute("data-voice-support", "supported")
    expect(mic_button).to_have_attribute("aria-pressed", "false")
    expect(mic_button).to_have_attribute("aria-label", "Start voice input")
    expect(mic_button).to_have_attribute("aria-describedby", "ai-voice-disclosure")

    input_box.fill("Draft: ")
    mic_button.click()
    expect(mic_button).to_have_attribute("aria-pressed", "true")
    expect(mic_button).to_have_attribute("aria-label", "Stop voice input")
    expect(stage).to_have_attribute("data-ai-state", "listening")
    expect(stage).to_have_attribute("data-voice-state", "requesting")
    assert page.evaluate("window.AbhiGlyph.getMode()") == "listening"

    voice_options = page.evaluate(
        """() => {
            const rec = window.__voiceMock.current();
            return {
                started: rec.started,
                continuous: rec.continuous,
                interim: rec.interimResults,
                lang: rec.lang,
                maxAlternatives: rec.maxAlternatives,
            };
        }"""
    )
    assert voice_options == {
        "started": True,
        "continuous": True,
        "interim": True,
        "lang": "en",
        "maxAlternatives": 1,
    }

    page.evaluate("window.__voiceMock.emitStart()")
    expect(stage).to_have_attribute("data-voice-state", "listening")
    expect(page.locator(".ai-pending")).to_contain_text("Listening")

    page.evaluate("window.__voiceMock.emitSpeechStart()")
    assert page.evaluate("window.AbhiGlyph.getAmplitude()") > 0.5

    page.evaluate("window.__voiceMock.emitResult([{ text: 'voice', final: false }])")
    expect(input_box).to_have_value("Draft: voice")
    assert page.evaluate("window.AbhiGlyph.getAmplitude()") > 0.4

    page.evaluate("window.__voiceMock.emitResult([{ text: 'voice input', final: true }])")
    expect(input_box).to_have_value("Draft: voice input")
    expect(stage).to_have_attribute("data-ai-state", "listening")

    mic_button.click()
    expect(page.locator(".ai-pending")).to_contain_text("Finishing voice input")
    assert page.evaluate("window.__voiceMock.current().stopCalls") == 1
    page.evaluate("window.__voiceMock.emitEnd()")

    expect(stage).to_have_attribute("data-ai-state", "idle")
    expect(stage).to_have_attribute("data-voice-state", "idle")
    expect(mic_button).to_have_attribute("aria-pressed", "false")
    expect(mic_button).to_have_attribute("aria-label", "Start voice input")
    expect(page.locator(".ai-pending")).to_contain_text("Voice input stopped")
    expect(input_box).to_have_value("Draft: voice input")
    assert page.evaluate("window.AbhiGlyph.getAmplitude()") == 0
    assert page.evaluate("window.AbhiGlyph.getMode()") == "idle"

    input_box.fill("Draft: voice input edited")
    provider.enqueue(tokens=["Voice reply."])
    input_box.press("Enter")
    expect(page.locator(".ai-message--user .ai-message-bubble")).to_have_text("Draft: voice input edited")
    expect(page.locator(".ai-message--assistant")).to_have_attribute("data-status", "complete")
    expect(page.locator(".ai-message--assistant .ai-message-bubble")).to_have_text("Voice reply.")
    assert _message_payloads(provider)[0][-1] == {
        "role": "user",
        "content": "Draft: voice input edited",
    }


def test_voice_permission_and_recognition_errors_are_recoverable(
    provider: Any, page: Page, base_url: str
) -> None:
    page.add_init_script(VOICE_MOCK_SCRIPT)
    page.goto(f"{base_url}/chat")
    stage = page.locator("[data-ai-root]")
    input_box = page.locator("[data-ai-input]")
    mic_button = page.locator("[data-mic]")
    notice = page.locator(".ai-pending")

    mic_button.click()
    page.evaluate("window.__voiceMock.emitError('not-allowed')")
    page.evaluate("window.__voiceMock.emitEnd()")
    expect(notice).to_contain_text("Microphone permission was blocked")
    expect(notice).to_have_class("ai-pending is-notice")
    expect(stage).to_have_attribute("data-ai-state", "idle")
    expect(mic_button).to_have_attribute("aria-pressed", "false")
    expect(mic_button).to_be_enabled()
    expect(input_box).to_be_focused()

    mic_button.click()
    page.evaluate("window.__voiceMock.emitStart()")
    page.evaluate("window.__voiceMock.emitError('no-speech')")
    page.evaluate("window.__voiceMock.emitEnd()")
    expect(notice).to_contain_text("No speech was detected")
    expect(notice).to_have_class("ai-pending is-notice")
    expect(input_box).to_have_value("")
    expect(mic_button).to_have_attribute("aria-pressed", "false")

    mic_button.click()
    page.evaluate("window.__voiceMock.emitStart()")
    page.evaluate("window.__voiceMock.emitResult([{ text: 'Recovered transcript', final: true }])")
    page.evaluate("window.__voiceMock.emitEnd()")
    expect(input_box).to_have_value("Recovered transcript")
    expect(notice).to_contain_text("Voice input ended")
    expect(mic_button).to_have_attribute("aria-pressed", "false")
    assert provider.requests == []


def test_voice_input_unsupported_falls_back_to_text_input(provider: Any, page: Page, base_url: str) -> None:
    page.add_init_script(NO_VOICE_SCRIPT)
    page.goto(f"{base_url}/chat")
    stage = page.locator("[data-ai-root]")
    input_box = page.locator("[data-ai-input]")
    mic_button = page.locator("[data-mic]")
    notice = page.locator(".ai-pending")

    expect(mic_button).to_have_attribute("data-voice-support", "unsupported")
    expect(mic_button).to_have_attribute(
        "aria-label", "Voice input unavailable in this browser; type your question instead"
    )
    expect(page.locator("#ai-voice-disclosure")).to_be_visible()

    mic_button.click()
    expect(notice).to_contain_text("Voice input isn't available in this browser")
    expect(input_box).to_be_focused()
    expect(stage).to_have_attribute("data-ai-state", "idle")
    expect(mic_button).to_have_attribute("aria-pressed", "false")

    provider.enqueue(tokens=["Typed reply."])
    input_box.fill("Typed question")
    input_box.press("Enter")
    expect(page.locator(".ai-message--user .ai-message-bubble")).to_have_text("Typed question")
    expect(page.locator(".ai-message--assistant .ai-message-bubble")).to_have_text("Typed reply.")
    assert _message_payloads(provider)[0][-1] == {"role": "user", "content": "Typed question"}


def test_voice_microphone_stops_on_pagehide_escape_and_user_edit(
    provider: Any, page: Page, base_url: str
) -> None:
    page.add_init_script(VOICE_MOCK_SCRIPT)
    page.goto(f"{base_url}/chat")
    stage = page.locator("[data-ai-root]")
    input_box = page.locator("[data-ai-input]")
    mic_button = page.locator("[data-mic]")
    notice = page.locator(".ai-pending")

    mic_button.click()
    page.evaluate("window.__voiceMock.emitStart()")
    page.evaluate("window.dispatchEvent(new Event('pagehide'))")
    expect(stage).to_have_attribute("data-ai-state", "idle")
    expect(mic_button).to_have_attribute("aria-pressed", "false")
    expect(notice).to_contain_text("Voice input stopped")
    assert page.evaluate("window.__voiceMock.current().abortCalls") == 1
    assert page.evaluate("window.AbhiGlyph.getAmplitude()") == 0

    mic_button.click()
    page.evaluate("window.__voiceMock.emitStart()")
    page.keyboard.press("Escape")
    expect(stage).to_have_attribute("data-ai-state", "idle")
    expect(mic_button).to_have_attribute("aria-pressed", "false")
    expect(notice).to_contain_text("Voice input stopped")
    assert page.evaluate("window.__voiceMock.current().abortCalls") == 1

    mic_button.click()
    page.evaluate("window.__voiceMock.emitStart()")
    page.evaluate("window.__voiceMock.emitResult([{ text: 'hello', final: false }])")
    expect(input_box).to_have_value("hello")
    input_box.type("!")
    expect(input_box).to_have_value("hello!")
    expect(stage).to_have_attribute("data-ai-state", "idle")
    expect(mic_button).to_have_attribute("aria-pressed", "false")
    expect(notice).to_contain_text("Voice input stopped")
    assert page.evaluate("window.__voiceMock.current().abortCalls") == 1
    assert page.evaluate("window.AbhiGlyph.getAmplitude()") == 0
    assert provider.requests == []


def test_voice_controls_and_disclosure_are_responsive(page: Page, base_url: str) -> None:
    page.add_init_script(VOICE_MOCK_SCRIPT)
    page.goto(f"{base_url}/chat")
    disclosure = page.locator("#ai-voice-disclosure")
    mic_button = page.locator("[data-mic]")
    stage = page.locator("[data-ai-root]")

    for width, height in ((1440, 900), (1024, 768), (768, 1024), (390, 844), (360, 740)):
        page.set_viewport_size({"width": width, "height": height})
        page.wait_for_timeout(100)
        overflow = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
        assert overflow <= 1
        expect(disclosure).to_be_visible()

        disclosure_box = disclosure.bounding_box()
        assert disclosure_box is not None
        assert disclosure_box["x"] >= -1
        assert disclosure_box["x"] + disclosure_box["width"] <= width + 1

        for selector in ("[data-mic]", ".ai-send"):
            box = page.locator(selector).bounding_box()
            assert box is not None
            assert box["width"] >= 34
            assert box["height"] >= 34
            assert box["x"] >= -1
            assert box["x"] + box["width"] <= width + 1

    page.set_viewport_size({"width": 390, "height": 844})
    page.wait_for_timeout(100)
    mic_button.click()
    page.evaluate("window.__voiceMock.emitStart()")
    expect(mic_button).to_have_attribute("aria-pressed", "true")
    expect(stage).to_have_attribute("data-ai-state", "listening")
    expect(disclosure).to_be_visible()
    overflow = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
    assert overflow <= 1
    mic_box = mic_button.bounding_box()
    assert mic_box is not None
    assert mic_box["x"] >= -1
    assert mic_box["x"] + mic_box["width"] <= 391
    page.evaluate("window.__voiceMock.emitEnd()")
    expect(stage).to_have_attribute("data-ai-state", "idle")
