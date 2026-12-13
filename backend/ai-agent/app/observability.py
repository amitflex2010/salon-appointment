"""Request protection and structured observability middleware.

The in-process limiter is shared through Redis when redis_url is set, and falls back to
per-process counting when it is not set or Redis is unreachable.
"""
from __future__ import annotations
import hashlib, json, logging, re, time
from collections import deque
from datetime import datetime, timezone
from threading import Lock
from uuid import uuid4
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from .rate_limit import RedisRateLimiter

class JsonFormatter(logging.Formatter):
    def format(self, record):
        data = {"timestamp": datetime.fromtimestamp(record.created, timezone.utc).isoformat(),
                "level": record.levelname, "logger": record.name, "message": record.getMessage()}
        for key in ("correlation_id", "method", "path", "status_code", "duration_ms", "client_ip", "error_code"):
            value = getattr(record, key, None)
            if value is not None: data[key] = value
        if record.exc_info: data["exception"] = self.formatException(record.exc_info)
        return json.dumps(data, separators=(",", ":"), default=str)

def configure_json_logging(level):
    handler = logging.StreamHandler(); handler.setFormatter(JsonFormatter())
    root = logging.getLogger(); root.handlers.clear(); root.addHandler(handler)
    root.setLevel(getattr(logging, level.upper(), logging.INFO))

class RequestProtectionMiddleware(BaseHTTPMiddleware):
    def __init__(self, app, *, default_limit=60, default_window=60, mutation_limit=20, chat_limit=15, max_body_bytes=1048576, redis_url=None, redis_prefix='ai-agent'):
        super().__init__(app); self.default_limit=max(1,default_limit); self.default_window=max(1,default_window)
        self.mutation_limit=max(1,mutation_limit); self.chat_limit=max(1,chat_limit); self.max_body_bytes=max(1024,max_body_bytes)
        self._hits={}; self._lock=Lock(); self._logger=logging.getLogger("salon.http")
        self._shared=RedisRateLimiter(redis_url,redis_prefix) if redis_url else None
    async def _check(self,key,limit):
        if self._shared:
            result=await self._shared.allow(key,limit,self.default_window)
            if result is not None: return result
        return self._allow(key,time.monotonic(),limit)
    def _limit_for(self, request):
        path=request.url.path
        if path.startswith("/health/") or request.method=="OPTIONS": return "exempt",0
        if path in ("/chat","/web/chat"): return "chat",self.chat_limit
        if request.method in {"POST","PATCH","PUT","DELETE"}: return "mutation",self.mutation_limit
        return "default",self.default_limit
    def _allow(self,key,now,limit):
        with self._lock:
            bucket=self._hits.setdefault(key,deque()); cutoff=now-self.default_window
            while bucket and bucket[0]<=cutoff: bucket.popleft()
            if len(bucket)>=limit: return False,max(1,int(bucket[0]+self.default_window-now+0.999))
            bucket.append(now)
            if len(self._hits)>10000:
                for old_key in list(self._hits)[:2000]:
                    old=self._hits[old_key]
                    while old and old[0]<=cutoff: old.popleft()
                    if not old: self._hits.pop(old_key,None)
            return True,0
    async def dispatch(self,request:Request,call_next):
        supplied=request.headers.get("X-Correlation-ID","")
        cid=supplied if re.fullmatch(r"[A-Za-z0-9._:-]{1,100}",supplied) else str(uuid4())
        request.state.correlation_id=cid; started=time.perf_counter(); path=request.url.path
        ip=request.client.host if request.client else "unknown"
        try:
            length=request.headers.get("content-length")
            try: declared=int(length) if length is not None else 0
            except ValueError:
                response=JSONResponse({"detail":"Invalid Content-Length","error_code":"INVALID_CONTENT_LENGTH","correlation_id":cid},status_code=400); declared=0
            if length is not None and (not length.isdigit() or declared<0):
                response=JSONResponse({"detail":"Invalid Content-Length","error_code":"INVALID_CONTENT_LENGTH","correlation_id":cid},status_code=400)
            elif declared>self.max_body_bytes:
                response=JSONResponse({"detail":"Request body too large","error_code":"REQUEST_TOO_LARGE","correlation_id":cid},status_code=413)
            else:
                scope,limit=self._limit_for(request)
                if scope!="exempt":
                    # Public web routes are limited by address: a made-up key header must not open a new bucket.
                    key="" if path.startswith("/web/") else request.headers.get("x-api-key",""); principal=hashlib.sha256(key.encode()).hexdigest()[:16] if key else ip
                    allowed,retry=await self._check(f"{scope}:{principal}:{ip}",limit)
                    if not allowed:
                        response=JSONResponse({"detail":"Rate limit exceeded. Please retry later.","error_code":"RATE_LIMIT_EXCEEDED","retryable":True,"correlation_id":cid},status_code=429,headers={"Retry-After":str(retry)})
                    else: response=await call_next(request)
                else: response=await call_next(request)
        except Exception:
            self._logger.exception("request_processing_failed",extra={"correlation_id":cid,"method":request.method,"path":path})
            response=JSONResponse({"detail":"Internal server error","error_code":"INTERNAL_ERROR","correlation_id":cid},status_code=500)
        response.headers["X-Correlation-ID"]=cid
        response.headers["X-Content-Type-Options"]="nosniff"; response.headers["X-Frame-Options"]="DENY"
        response.headers["Referrer-Policy"]="no-referrer"
        self._logger.info("http_request",extra={"correlation_id":cid,"method":request.method,"path":path,
            "status_code":response.status_code,"duration_ms":round((time.perf_counter()-started)*1000,2),"client_ip":ip})
        return response
