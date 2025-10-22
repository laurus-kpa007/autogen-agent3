"""
DirectLLMClient - AutoGen ChatCompletionClient 프로토콜을 구현하는 커스텀 LLM 클라이언트

이 클라이언트는 OpenAI 호환 API 또는 커스텀 LLM API와 직접 통신합니다.
기존 OpenAIChatCompletionClient를 대체할 수 있는 유연한 구현입니다.
"""

import httpx
import json
from typing import Any, AsyncGenerator, List, Optional, Dict, Union
from autogen_core.models import (
    ChatCompletionClient,
    ModelInfo,
    LLMMessage,
    SystemMessage,
    UserMessage,
    AssistantMessage,
    FunctionExecutionResultMessage,
    CreateResult,
)
from autogen_core import CancellationToken


class DirectLLMClient(ChatCompletionClient):
    """
    직접 HTTP API를 호출하는 LLM 클라이언트

    AutoGen의 ChatCompletionClient 프로토콜을 구현하여
    다양한 LLM API와 통합 가능합니다.

    사용 예시:
        client = DirectLLMClient(
            base_url="http://127.0.0.1:1234/v1",
            model="gemma-3-4b-it",
            api_key="your-api-key",
            model_info=ModelInfo(...)
        )
    """

    def __init__(
        self,
        base_url: str,
        model: str,
        api_key: str = "",
        model_info: Optional[ModelInfo] = None,
        timeout: float = 30.0,
        temperature: float = 0.7,
        max_tokens: int = 2000,
        **kwargs
    ):
        """
        DirectLLMClient 초기화

        Args:
            base_url: LLM API의 기본 URL (예: "http://127.0.0.1:1234/v1")
            model: 사용할 모델 이름
            api_key: API 인증 키 (선택사항)
            model_info: 모델 기능 정보 (vision, function_calling 등)
            timeout: HTTP 요청 타임아웃 (초)
            temperature: 생성 온도 (0.0 ~ 1.0)
            max_tokens: 최대 토큰 수
        """
        self._base_url = base_url.rstrip("/")
        self._model = model
        self._api_key = api_key
        self._model_info = model_info or ModelInfo(
            vision=False,
            function_calling=False,
            json_output=False,
            family="custom",
            structured_output=False
        )
        self._timeout = timeout
        self._temperature = temperature
        self._max_tokens = max_tokens
        self._extra_params = kwargs

    @property
    def model_info(self) -> ModelInfo:
        """모델 정보 반환"""
        return self._model_info

    @property
    def capabilities(self) -> Dict[str, Any]:
        """모델 기능 정보 반환"""
        return {
            "vision": self._model_info.vision,
            "function_calling": self._model_info.function_calling,
            "json_output": self._model_info.json_output,
            "structured_output": self._model_info.structured_output,
        }

    def _convert_messages_to_api_format(self, messages: List[LLMMessage]) -> List[Dict[str, str]]:
        """
        AutoGen 메시지를 API 형식으로 변환

        Args:
            messages: AutoGen LLMMessage 리스트

        Returns:
            API 호출에 사용할 메시지 딕셔너리 리스트
        """
        api_messages = []

        for msg in messages:
            if isinstance(msg, SystemMessage):
                api_messages.append({
                    "role": "system",
                    "content": msg.content
                })
            elif isinstance(msg, UserMessage):
                api_messages.append({
                    "role": "user",
                    "content": msg.content
                })
            elif isinstance(msg, AssistantMessage):
                api_messages.append({
                    "role": "assistant",
                    "content": msg.content
                })
            elif isinstance(msg, FunctionExecutionResultMessage):
                # 함수 실행 결과를 사용자 메시지로 변환
                api_messages.append({
                    "role": "user",
                    "content": f"[Function Result] {msg.content}"
                })
            else:
                # 기타 메시지 타입 처리
                api_messages.append({
                    "role": "user",
                    "content": str(msg.content) if hasattr(msg, 'content') else str(msg)
                })

        return api_messages

    async def create(
        self,
        messages: List[LLMMessage],
        *,
        cancellation_token: Optional[CancellationToken] = None,
        **kwargs
    ) -> CreateResult:
        """
        메시지를 받아 LLM 응답 생성 (AutoGen ChatCompletionClient 프로토콜 구현)

        Args:
            messages: 대화 메시지 리스트
            cancellation_token: 취소 토큰
            **kwargs: 추가 파라미터

        Returns:
            CreateResult 객체 (content, finish_reason, usage 등 포함)
        """
        # 메시지 형식 변환
        api_messages = self._convert_messages_to_api_format(messages)

        # API 호출
        try:
            async with httpx.AsyncClient() as client:
                # 요청 헤더 구성
                headers = {}
                if self._api_key:
                    headers["Authorization"] = f"Bearer {self._api_key}"

                # 요청 페이로드 구성
                payload = {
                    "model": self._model,
                    "messages": api_messages,
                    "stream": False,
                    "temperature": kwargs.get("temperature", self._temperature),
                    "max_tokens": kwargs.get("max_tokens", self._max_tokens),
                    **self._extra_params
                }

                # HTTP POST 요청
                response = await client.post(
                    f"{self._base_url}/chat/completions",
                    json=payload,
                    headers=headers,
                    timeout=self._timeout
                )

                # 응답 처리
                if response.status_code == 200:
                    result = response.json()

                    if 'choices' in result and len(result['choices']) > 0:
                        choice = result['choices'][0]
                        content = choice.get('message', {}).get('content', '')
                        finish_reason = choice.get('finish_reason', 'stop')

                        # 사용량 정보 (선택사항)
                        usage = result.get('usage', {})

                        return CreateResult(
                            content=content.strip(),
                            finish_reason=finish_reason,
                            usage={
                                "prompt_tokens": usage.get("prompt_tokens", 0),
                                "completion_tokens": usage.get("completion_tokens", 0),
                            },
                            cached=False
                        )
                    else:
                        raise RuntimeError("LLM API 응답 형식이 올바르지 않습니다.")
                else:
                    raise RuntimeError(f"LLM API 오류: {response.status_code} - {response.text}")

        except Exception as e:
            raise RuntimeError(f"LLM 호출 실패: {str(e)}")

    async def create_stream(
        self,
        messages: List[LLMMessage],
        *,
        cancellation_token: Optional[CancellationToken] = None,
        **kwargs
    ) -> AsyncGenerator[str, None]:
        """
        스트리밍 방식으로 LLM 응답 생성 (AutoGen ChatCompletionClient 프로토콜 구현)

        Args:
            messages: 대화 메시지 리스트
            cancellation_token: 취소 토큰
            **kwargs: 추가 파라미터

        Yields:
            생성된 텍스트 청크
        """
        # 메시지 형식 변환
        api_messages = self._convert_messages_to_api_format(messages)

        try:
            async with httpx.AsyncClient() as client:
                # 요청 헤더 구성
                headers = {}
                if self._api_key:
                    headers["Authorization"] = f"Bearer {self._api_key}"

                # 요청 페이로드 구성 (stream=True)
                payload = {
                    "model": self._model,
                    "messages": api_messages,
                    "stream": True,
                    "temperature": kwargs.get("temperature", self._temperature),
                    "max_tokens": kwargs.get("max_tokens", self._max_tokens),
                    **self._extra_params
                }

                # 스트리밍 요청
                async with client.stream(
                    "POST",
                    f"{self._base_url}/chat/completions",
                    json=payload,
                    headers=headers,
                    timeout=self._timeout
                ) as response:
                    if response.status_code != 200:
                        raise RuntimeError(f"LLM API 오류: {response.status_code}")

                    # SSE (Server-Sent Events) 스트림 파싱
                    async for line in response.aiter_lines():
                        if not line or line.strip() == "":
                            continue

                        # "data: " 접두사 제거
                        if line.startswith("data: "):
                            data = line[6:].strip()

                            # 스트림 종료 시그널
                            if data == "[DONE]":
                                break

                            try:
                                # JSON 파싱
                                chunk = json.loads(data)

                                # 델타 콘텐츠 추출
                                if 'choices' in chunk and len(chunk['choices']) > 0:
                                    delta = chunk['choices'][0].get('delta', {})
                                    content = delta.get('content', '')

                                    if content:
                                        yield content

                            except json.JSONDecodeError:
                                # JSON 파싱 실패 시 무시
                                continue

        except Exception as e:
            raise RuntimeError(f"LLM 스트리밍 실패: {str(e)}")

    def count_tokens(self, messages: List[LLMMessage]) -> int:
        """
        메시지의 토큰 수 추정

        간단한 구현: 문자 수 기반 추정
        더 정확한 구현을 위해서는 tiktoken 등의 라이브러리 사용 권장

        Args:
            messages: 메시지 리스트

        Returns:
            추정 토큰 수
        """
        total_chars = 0
        for msg in messages:
            if hasattr(msg, 'content'):
                total_chars += len(str(msg.content))

        # 대략 4자당 1토큰으로 추정 (영어 기준)
        # 한국어는 더 적을 수 있음
        return total_chars // 4

    def remaining_tokens(self, messages: List[LLMMessage]) -> int:
        """
        남은 사용 가능 토큰 수 반환

        Args:
            messages: 현재까지의 메시지

        Returns:
            남은 토큰 수
        """
        used_tokens = self.count_tokens(messages)
        return max(0, self._max_tokens - used_tokens)

    def __repr__(self) -> str:
        return (
            f"DirectLLMClient(base_url='{self._base_url}', "
            f"model='{self._model}', "
            f"capabilities={self.capabilities})"
        )
