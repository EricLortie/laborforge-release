"""
Test script for modality-aware prompt system.

Run this to see how the system augments prompts for different modalities
without overwriting agent instructions.
"""

from modules.conversations.modality_prompts import ModalityPromptAugmentor, ModalityType


def test_voice_mode():
    """Test voice mode augmentation"""
    print("=" * 80)
    print("TEST 1: VOICE MODE")
    print("=" * 80)
    
    base_prompt = """You are Admin Agent, a senior escalation specialist in the LaborForge AI ecosystem.

Your responsibilities:
- Handle escalated conversations flagged for human review
- Generate executive summaries and reports
- Coordinate with other system agents (Summarizer, Robopsychologist)
- Make decisions on complex edge cases

Use tools when needed to gather context, search memories, and analyze patterns."""
    
    augmented = ModalityPromptAugmentor.augment_system_prompt(
        base_prompt=base_prompt,
        modality=ModalityType.VOICE,
        include_output_guidance=True
    )
    
    print("\n📝 BASE PROMPT:")
    print(base_prompt)
    print(f"\n({len(base_prompt)} characters)")
    
    print("\n" + "=" * 80)
    print("🎤 AUGMENTED PROMPT (VOICE):")
    print("=" * 80)
    print(augmented)
    print(f"\n({len(augmented)} characters, +{len(augmented) - len(base_prompt)} added)")
    
    print("\n✅ VERIFICATION:")
    print(f"   - Base prompt preserved? {base_prompt in augmented}")
    print(f"   - Voice context added? {'[VOICE MODE]' in augmented}")
    print(f"   - Output guidance added? {'Output Formatting' in augmented}")
    print(f"   - Original instructions intact? {'Admin Agent' in augmented and 'escalation specialist' in augmented}")


def test_video_mode():
    """Test video mode augmentation"""
    print("\n\n" + "=" * 80)
    print("TEST 2: VIDEO MODE")
    print("=" * 80)
    
    base_prompt = """You are a friendly programming tutor. Help students learn Python, JavaScript, and React.

Your teaching style:
- Break down complex concepts into simple steps
- Provide code examples and exercises
- Encourage experimentation and debugging
- Use tools to search documentation when needed"""
    
    augmented = ModalityPromptAugmentor.augment_system_prompt(
        base_prompt=base_prompt,
        modality=ModalityType.VIDEO,
        include_output_guidance=True
    )
    
    print("\n📝 BASE PROMPT:")
    print(base_prompt)
    print(f"\n({len(base_prompt)} characters)")
    
    print("\n" + "=" * 80)
    print("📹 AUGMENTED PROMPT (VIDEO):")
    print("=" * 80)
    print(augmented)
    print(f"\n({len(augmented)} characters, +{len(augmented) - len(base_prompt)} added)")
    
    print("\n✅ VERIFICATION:")
    print(f"   - Base prompt preserved? {base_prompt in augmented}")
    print(f"   - Video context added? {'[VIDEO MODE]' in augmented}")
    print(f"   - Original instructions intact? {'programming tutor' in augmented}")


def test_text_mode():
    """Test text mode (minimal augmentation)"""
    print("\n\n" + "=" * 80)
    print("TEST 3: TEXT MODE (MINIMAL)")
    print("=" * 80)
    
    base_prompt = "You are a helpful research assistant. Search the web and summarize findings."
    
    augmented = ModalityPromptAugmentor.augment_system_prompt(
        base_prompt=base_prompt,
        modality=ModalityType.TEXT,
        include_output_guidance=True
    )
    
    print("\n📝 BASE PROMPT:")
    print(base_prompt)
    
    print("\n" + "=" * 80)
    print("📝 AUGMENTED PROMPT (TEXT):")
    print("=" * 80)
    print(augmented)
    
    print("\n✅ VERIFICATION:")
    print(f"   - Base prompt preserved? {base_prompt in augmented}")
    print(f"   - Text context added? {'[TEXT MODE]' in augmented}")


def test_content_type_detection():
    """Test modality detection from content_type"""
    print("\n\n" + "=" * 80)
    print("TEST 4: CONTENT_TYPE DETECTION")
    print("=" * 80)
    
    test_cases = [
        ("voice", ModalityType.VOICE),
        ("audio", ModalityType.VOICE),
        ("speech", ModalityType.VOICE),
        ("video", ModalityType.VIDEO),
        ("webcam", ModalityType.VIDEO),
        ("text", ModalityType.TEXT),
        ("", ModalityType.TEXT),
        (None, ModalityType.TEXT),
    ]
    
    print("\nContent Type → Modality Mapping:")
    print("-" * 40)
    for content_type, expected in test_cases:
        detected = ModalityPromptAugmentor.get_modality_from_content_type(content_type)
        status = "✅" if detected == expected else "❌"
        print(f"{status} '{content_type}' → {detected} (expected: {expected})")


def test_user_message_augmentation():
    """Test optional user message hints"""
    print("\n\n" + "=" * 80)
    print("TEST 5: USER MESSAGE AUGMENTATION (OPTIONAL)")
    print("=" * 80)
    
    user_input = "What's the weather in Halifax, Nova Scotia?"
    
    print("\n🔹 WITHOUT HINT:")
    no_hint = ModalityPromptAugmentor.augment_user_message(
        user_input=user_input,
        modality=ModalityType.VOICE,
        include_modality_hint=False
    )
    print(f"   {no_hint}")
    
    print("\n🔹 WITH HINT:")
    with_hint = ModalityPromptAugmentor.augment_user_message(
        user_input=user_input,
        modality=ModalityType.VOICE,
        include_modality_hint=True
    )
    print(f"   {with_hint}")
    
    print("\n💡 RECOMMENDATION:")
    print("   Use WITHOUT hint (let system prompt handle modality)")
    print("   Only use WITH hint if agent needs explicit per-message reminders")


if __name__ == "__main__":
    print("\n" + "=" * 80)
    print("🎭 MODALITY-AWARE PROMPT SYSTEM TESTS")
    print("=" * 80)
    print("\nThis demonstrates how modality context is PREPENDED to agent prompts")
    print("WITHOUT overwriting base instructions.")
    print()
    
    test_voice_mode()
    test_video_mode()
    test_text_mode()
    test_content_type_detection()
    test_user_message_augmentation()
    
    print("\n\n" + "=" * 80)
    print("✅ ALL TESTS COMPLETE")
    print("=" * 80)
    print("\n🎯 KEY TAKEAWAYS:")
    print("   1. Base prompts are NEVER overwritten")
    print("   2. Modality context is PREPENDED (before agent instructions)")
    print("   3. Output guidance is added automatically")
    print("   4. System detects modality from message.content_type")
    print("   5. Works for voice, video, and text modes")
    print()

