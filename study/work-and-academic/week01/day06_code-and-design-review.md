---
deck: work-and-academic
date: '2026-12-06'
week: 1
day: 6
topic: 코드·설계 리뷰와 건설적 피드백
tags:
- engineering
- review
license: CC0-1.0
guard_verified: true
---

## 1. edge case
- **meaning:** an unusual or extreme input scenario that can trigger hidden bugs
- **meaning_ko:** 예외 상황, 경계 사례(엣지 케이스)
- **example:** Always write a test for the empty-file edge case.
- **drill_past:** A weird punctuation edge case broke the naive regex.
- **drill_question:** What edge case surprised you the most in a project you built?
- **dialogue_a:** The subtitle parser works great on clean English captions.
- **dialogue_b:** Nice! Did you test the edge case where auto-captions repeat lines?

## 2. bottleneck
- **meaning:** the slowest single step that limits the speed of the whole system
- **meaning_ko:** 병목 구간
- **example:** Reloading the model on every request was our biggest bottleneck.
- **drill_past:** Profiling revealed that disk reads were the real bottleneck.
- **drill_question:** How do you usually hunt down a performance bottleneck?
- **dialogue_a:** Why does generating a reply take eight seconds right now?
- **dialogue_b:** Reloading the weights each turn is the bottleneck — let's cache it in memory.

## 3. weigh the trade-off
- **meaning:** to evaluate what you gain versus what you sacrifice with a design choice
- **meaning_ko:** 트레이드오프(장단점)를 저울질하다
- **example:** When choosing quantization, weigh the trade-off between size and accuracy.
- **drill_past:** We weighed the trade-off and kept the dependency list tiny.
- **drill_question:** What design trade-off do you face most often in your work?
- **dialogue_a:** Should we use a 4B model or a 14B model on a thin laptop?
- **dialogue_b:** Weigh the trade-off: 4B responds in two seconds and leaves plenty of RAM.

## 4. minor nitpick
- **meaning:** a tiny, non-blocking style suggestion during a review
- **meaning_ko:** 사소한 지적(니픽, 큰 문제는 아닌 작은 의견)
- **example:** Just a minor nitpick: renaming this helper would make it clearer.
- **drill_past:** All tests passed, and the reviewer left only two minor nitpicks.
- **drill_question:** Why is labeling small style notes as a 'minor nitpick' helpful in reviews?
- **dialogue_a:** Any big issues in my pull request?
- **dialogue_b:** Logic looks solid! Just one minor nitpick on a variable name.

## 5. clean up
- **meaning:** to remove dead code, clutter, or messy formatting
- **meaning_ko:** 깔끔하게 정리하다
- **example:** Let us clean up those temporary debug prints before pushing.
- **drill_past:** Running the linter helped clean up unused imports fast.
- **drill_question:** Do you clean up messy drafts as you go or at the very end?
- **dialogue_a:** Is the branch ready to merge?
- **dialogue_b:** Give me five minutes to clean up two long functions first.

## 6. under the hood
- **meaning:** inside the internal implementation hidden behind a simple interface
- **meaning_ko:** 내부적으로, 보이지 않는 뒷단에서
- **example:** The app looks minimal, yet runs three neural models under the hood.
- **drill_past:** Looking under the hood explained why startup was fast.
- **drill_question:** Do you enjoy peeking under the hood of tools you use daily?
- **dialogue_a:** Wow, how does the desktop window start so fast without Electron?
- **dialogue_b:** Under the hood, it uses the built-in Windows WebView2 runtime.

## 7. makes total sense
- **meaning:** completely clear, logical, and agreeable
- **meaning_ko:** 완전히 납득이 가다, 정말 말이 되다
- **example:** Separating public decks from private audio makes total sense.
- **drill_past:** Once she drew the folder diagram, the layout made total sense.
- **drill_question:** What architecture principle immediately made total sense to you?
- **dialogue_a:** We key progress by chunk phrase so changing pace never wipes progress.
- **dialogue_b:** Oh, that makes total sense! Super thoughtful design.
