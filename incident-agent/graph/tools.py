def run_tool(action: str, target: str) -> str:
    if action == "search_logs":
        return f"[LOG] ({target}) DBConnectionPoolExhausted: wait_ms=5020 at CheckoutService.charge"
    if action == "search_code":
        return f"[CODE] ({target}) src/db/pool.py:48 max_connections=32, no circuit breaker on retry"
    if action == "propose_fix":
        return f"[FIX_PLAN] ({target}) 建议扩容连接池 + 增加降级开关"
    return "[NOOP]"
