"""Full memory integration test (requires chromadb + model)"""
import sys, os
# Set HF endpoint before any imports
os.environ["HF_ENDPOINT"] = "https://hf-mirror.com"
project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, project_root)

from short_memory import ShortMemory
from long_memory import LongMemoryStore
from pet_brain import PetBrain

print("=== Full Memory Integration Test ===\n")

# 1. ShortMemory test
print("1. ShortMemory:")
sm = ShortMemory()
sm.add_turn("user", "我喜欢吃火锅")
sm.add_turn("assistant", "火锅确实很棒呢！")
ctx = sm.get_context(2)
assert len(ctx) == 2
print(f"   OK: {len(ctx)} turns")
sm.save()
print(f"   OK: saved to {sm.save_path}")

# 2. LongMemory test (with real chromadb)
print("\n2. LongMemory:")
lm = LongMemoryStore(db_path="./pet_memory_db")
# Add memories synchronously
lm.add_memory_sync("用户喜欢吃火锅，特别是麻辣锅底")
lm.add_memory_sync("用户在北京工作，经常加班")
# Wait a bit for async ops if any
import time; time.sleep(0.5)
count = lm.count()
print(f"   OK: {count} memories stored")

# Query
results = lm.query_memory("用户喜欢吃什么", top_k=2)
print(f"   Query results: {len(results)}")
for r in results:
    print(f"     - {r[:60]}...")
assert len(results) > 0, "Should find at least 1 memory"

# 3. Brain integration
print("\n3. PetBrain integration:")
brain = PetBrain(monitor=None, short_memory=sm, long_memory=lm)
msgs = brain._build_memory_additional_messages("我想吃火锅")
print(f"   Memory messages: {len(msgs)}")
for m in msgs:
    role = m.get("role", "?")
    content = m.get("content", "")[:80]
    print(f"     [{role}] {content}...")
assert len(msgs) >= 2  # long memory + 2 short turns

brain.remember("我喜欢吃火锅", "火锅确实很棒")
print(f"   remember() OK")

# 4. Cleanup
lm.shutdown()
print("\n4. Cleanup OK")

print("\n=== ALL TESTS PASSED ===")
