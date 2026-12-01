---
name: perf-optimize
description: Measure and optimize bottlenecks — profile first, eliminate N+1 queries, redundant I/O, or unnecessary allocations/renders, and benchmark before/after.
category: performance
tags: performance, profiling, optimization, benchmark
mode: build
---

# Performance Optimization

Optimize based on measurements, never guesses.

## Workflow
1. **Measure Baseline**: Profile or time the slow path first and record numbers.
2. **Find the Bottleneck**: Look for N+1 queries, repeated disk/network I/O, quadratic loops, blocking calls on async loops, or unnecessary re-renders.
3. **Optimize**: Apply targeted fixes without sacrificing clarity or correctness.
4. **Verify**: Re-run benchmarks and functional tests to confirm speedup and zero regressions.
