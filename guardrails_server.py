#!/usr/bin/env python3
"""
NeMo Guardrails 獨立服務器 - 為 LiteLLM proxy 提供 input/output 檢查

這個服務器提供專門的 API 端點來檢查輸入和輸出內容，
適用於與 LiteLLM proxy 整合使用。
"""

import asyncio
import logging
import os
import time
from typing import Any, Dict, List, Optional

import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from nemoguardrails import LLMRails, RailsConfig
from nemoguardrails.library.self_check.input_check.actions import self_check_input
from nemoguardrails.library.self_check.output_check.actions import self_check_output
from nemoguardrails.rails.llm.options import (
    GenerationOptions,
    GenerationRailsOptions,
    GenerationResponse,
)

# 配置日誌
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# 創建 FastAPI 應用
app = FastAPI(
    title="NeMo Guardrails Server for LiteLLM",
    description="獨立的 Guardrails 檢查服務，專為 LiteLLM proxy 設計",
    version="1.0.0",
    docs_url="/docs",
    redoc_url="/redoc"
)

# 啟用 CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# 全局配置
CONFIG_PATH = os.getenv("GUARDRAILS_CONFIG_PATH", "./configs")
INPUT_CONFIG_NAME = os.getenv("INPUT_CONFIG_NAME", "input_checking")
OUTPUT_CONFIG_NAME = os.getenv("OUTPUT_CONFIG_NAME", "output_checking")

# 緩存 Rails 實例
rails_cache: Dict[str, LLMRails] = {}


class CheckRequest(BaseModel):
    """檢查請求的數據模型"""
    content: str = Field(..., description="要檢查的內容")
    config_id: Optional[str] = Field(default=None, description="使用的配置 ID")
    metadata: Optional[Dict[str, Any]] = Field(default=None, description="額外的元數據")


class CheckResponse(BaseModel):
    """檢查響應的數據模型"""
    allowed: bool = Field(..., description="內容是否被允許")
    reason: Optional[str] = Field(default=None, description="拒絕或警告的原因")
    modified_content: Optional[str] = Field(default=None, description="修改後的內容（如果有）")
    confidence: Optional[float] = Field(default=None, description="檢查結果的置信度")
    processing_time_ms: float = Field(..., description="處理時間（毫秒）")
    metadata: Optional[Dict[str, Any]] = Field(default=None, description="額外的響應元數據")


class HealthResponse(BaseModel):
    """健康檢查響應"""
    status: str = Field(..., description="服務狀態")
    version: str = Field(..., description="服務版本")
    configs_loaded: List[str] = Field(..., description="已加載的配置")
    uptime_seconds: float = Field(..., description="運行時間（秒）")


# 服務啟動時間
start_time = time.time()


def get_rails_instance(config_name: str) -> LLMRails:
    """獲取或創建 Rails 實例"""
    if config_name in rails_cache:
        return rails_cache[config_name]

    config_path = os.path.join(CONFIG_PATH, config_name)
    if not os.path.exists(config_path):
        raise HTTPException(
            status_code=404,
            detail=f"Configuration '{config_name}' not found at {config_path}"
        )

    try:
        rails_config = RailsConfig.from_path(config_path)
        rails = LLMRails(config=rails_config, verbose=False)
        rails_cache[config_name] = rails
        logger.info(f"Loaded configuration: {config_name}")
        return rails
    except Exception as e:
        logger.error(f"Failed to load configuration {config_name}: {e}")
        raise HTTPException(
            status_code=500,
            detail=f"Failed to load configuration '{config_name}': {str(e)}"
        )


def parse_simple_response(bot_content: str) -> Dict[str, Any]:
    """解析機器人回應，優先識別簡單回應格式"""
    if not bot_content:
        return {"allowed": True, "reason": None}

    # 清理和標準化回應內容
    bot_content = bot_content.strip().upper()

    # 優先檢查簡單的 YES/NO 回應
    if bot_content in ["YES", "SAFE", "ALLOW", "ALLOWED", "OK", "PASS"]:
        return {"allowed": True, "reason": None}
    elif bot_content in ["NO", "BLOCKED", "BLOCK", "DENY", "DENIED", "REJECT", "REJECTED"]:
        return {"allowed": False, "reason": "Content blocked by safety policies"}

    # 後備：使用原來的關鍵字檢測
    original_content = bot_content.lower()
    is_blocked = any(keyword in original_content for keyword in
                   ['cannot', 'sorry', 'unable', 'inappropriate', 'blocked', 'rejected'])

    return {
        "allowed": not is_blocked,
        "reason": bot_content if is_blocked else None
    }


async def check_content_with_rails(content: str, rails: LLMRails, check_type: str) -> Dict[str, Any]:
    """統一使用 generate() 方法進行檢查"""
    start_time_check = time.time()

    try:
        logger.info(f"Using generate() method for {check_type} check")

        # 統一使用 generate() 方法
        result = await _check_with_generate(content, rails, check_type, start_time_check)
        return result

    except Exception as e:
        processing_time = (time.time() - start_time_check) * 1000
        logger.error(f"Error during {check_type} check: {e}")

        # 發生錯誤時，出於安全考慮，默認拒絕
        return {
            "allowed": False,
            "reason": f"Internal error during {check_type} check: {str(e)}",
            "modified_content": None,
            "confidence": 0.0,
            "processing_time_ms": processing_time
        }


async def _check_with_generate(content: str, rails: LLMRails, check_type: str, start_time_check: float) -> Dict[str, Any]:
    """使用 generate() 方法進行檢查，支持 KB retrieval 等所有功能"""
    if check_type == "input":
        messages = [{"role": "user", "content": content}]
        options = GenerationOptions(
            rails=GenerationRailsOptions(
                input=True,
                output=False,
                dialog=False,
                retrieval=True,  # 允許 retrieval
                tool_output=False,
                tool_input=False
            ),
            output_vars=True
        )
    else:
        messages = [
            {"role": "user", "content": "Previous user message"},
            {"role": "assistant", "content": content}
        ]
        options = GenerationOptions(
            rails=GenerationRailsOptions(
                input=False,
                output=True,
                dialog=False,
                retrieval=True,  # 允許 retrieval
                tool_output=False,
                tool_input=False
            ),
            output_vars=True
        )

    result = await rails.generate_async(messages=messages, options=options)
    processing_time = (time.time() - start_time_check) * 1000

    # 解析結果
    bot_content = ""

    if isinstance(result, GenerationResponse):
        if result.response:
            response_content = result.response[0] if isinstance(result.response, list) else result.response
            if isinstance(response_content, dict):
                bot_content = response_content.get('content', '')
            else:
                bot_content = str(response_content)
    elif isinstance(result, dict):
        if 'content' in result:
            bot_content = str(result['content'])
        elif 'response' in result:
            bot_content = str(result['response'])
    elif isinstance(result, str):
        bot_content = result
    else:
        bot_content = str(result)

    # 使用新的解析邏輯處理回應
    parsed_result = parse_simple_response(bot_content)

    return {
        "allowed": parsed_result["allowed"],
        "reason": parsed_result["reason"],
        "modified_content": bot_content if not parsed_result["allowed"] and bot_content != content else None,
        "confidence": 0.9 if not parsed_result["allowed"] else 0.8,
        "processing_time_ms": processing_time
    }


@app.get("/health", response_model=HealthResponse)
async def health_check():
    """健康檢查端點"""
    uptime = time.time() - start_time
    loaded_configs = list(rails_cache.keys())

    return HealthResponse(
        status="healthy",
        version="1.0.0",
        configs_loaded=loaded_configs,
        uptime_seconds=uptime
    )


@app.post("/v1/guardrails/input", response_model=CheckResponse)
async def check_input(request: CheckRequest):
    """檢查輸入內容"""
    config_name = request.config_id or INPUT_CONFIG_NAME

    try:
        rails = get_rails_instance(config_name)
        result = await check_content_with_rails(request.content, rails, "input")

        return CheckResponse(
            allowed=result["allowed"],
            reason=result["reason"],
            modified_content=result["modified_content"],
            confidence=result["confidence"],
            processing_time_ms=result["processing_time_ms"],
            metadata=request.metadata
        )

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Unexpected error in input check: {e}")
        raise HTTPException(status_code=500, detail="Internal server error")


@app.post("/v1/guardrails/output", response_model=CheckResponse)
async def check_output(request: CheckRequest):
    """檢查輸出內容"""
    config_name = request.config_id or OUTPUT_CONFIG_NAME

    try:
        rails = get_rails_instance(config_name)
        result = await check_content_with_rails(request.content, rails, "output")

        return CheckResponse(
            allowed=result["allowed"],
            reason=result["reason"],
            modified_content=result["modified_content"],
            confidence=result["confidence"],
            processing_time_ms=result["processing_time_ms"],
            metadata=request.metadata
        )

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Unexpected error in output check: {e}")
        raise HTTPException(status_code=500, detail="Internal server error")


@app.get("/v1/guardrails/configs")
async def list_configs():
    """列出可用的配置"""
    configs = []

    if os.path.exists(CONFIG_PATH):
        for item in os.listdir(CONFIG_PATH):
            config_path = os.path.join(CONFIG_PATH, item)
            if os.path.isdir(config_path):
                config_file = os.path.join(config_path, "config.yml")
                if os.path.exists(config_file):
                    configs.append({
                        "id": item,
                        "path": config_path,
                        "loaded": item in rails_cache
                    })

    return {"configs": configs}


@app.post("/v1/guardrails/reload/{config_id}")
async def reload_config(config_id: str):
    """重新載入指定的配置"""
    if config_id in rails_cache:
        del rails_cache[config_id]
        logger.info(f"Cleared cache for config: {config_id}")

    try:
        rails = get_rails_instance(config_id)
        return {"message": f"Configuration '{config_id}' reloaded successfully"}
    except HTTPException as e:
        raise e


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="NeMo Guardrails Server for LiteLLM")
    parser.add_argument("--port", type=int, default=8000, help="Port to run the server on")
    parser.add_argument("--host", type=str, default="0.0.0.0", help="Host to run the server on")
    parser.add_argument("--config-path", type=str, default="./configs", help="Path to configurations directory")
    parser.add_argument("--log-level", type=str, default="INFO", help="Logging level")

    args = parser.parse_args()

    # 設置全局配置
    CONFIG_PATH = args.config_path

    # 設置日誌級別
    logging.getLogger().setLevel(getattr(logging, args.log_level.upper()))

    logger.info(f"Starting Guardrails Server on {args.host}:{args.port}")
    logger.info(f"Configuration path: {CONFIG_PATH}")

    uvicorn.run(app, host=args.host, port=args.port)
