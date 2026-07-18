"""Memory integration test (without chromadb installed)"""
import sys, os
os.environ['QT_QPA_PLATFORM_PLUGIN_PATH'] = r'C:\Users\小胡\AppData\Local\Programs\Python\Python312\Lib\site-packages\PyQt5\Qt5\plugins'
# Add project root (parent of tools/)
project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, project_root)

from utils import ENABLE_SHORT_MEMORY, ENABLE_LONG_MEMORY
from short_memory import ShortMemory
from long_memory import LongMemoryStore
from pet_brain import PetBrain

print(f"Config: SHORT={ENABLE_SHORT_MEMORY}, LONG={ENABLE_LONG_MEMORY}")

sm = ShortMemory()
lm = LongMemoryStore()
brain = PetBrain(monitor=None, short_memory=sm, long_memory=lm)

# Verify brain has memory modules
assert brain._short_memory is not None
assert brain._long_memory is not None
assert hasattr(brain, "remember")
print("  Brain has both memory modules + remember()")

# Test context building without chromadb
sm.add_turn("user", "我喜欢吃火锅")
sm.add_turn("assistant", "火锅确实很棒！")
msgs = brain._build_memory_additional_messages("测试")
print(f"  Memory messages: {len(msgs)} (expected >= 2)")
assert len(msgs) >= 2, f"Expected >= 2 messages, got {len(msgs)}"

# Test remember
brain.remember("你好", "你好呀，胡总")
print(f"  Short memory turns: {len(sm)} (expected 4)")

# Verify graceful degradation when chromadb is missing
print(f"  Long memory count: {lm.count()} (expected 0, chromadb not installed)")

# Verify cleanup doesn't crash
lm.shutdown()
print("  shutdown() OK")

print("\nAll integration tests PASSED")
