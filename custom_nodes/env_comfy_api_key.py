"""Persist the Comfy.org API key server-side.

The frontend keeps the API key in memory only, so it is lost on page reload.
This hook fills `api_key_comfy_org` from the COMFY_API_KEY env var (see .env)
for every queued prompt that carries no credentials of its own.
"""
import logging
import os

import server

NODE_CLASS_MAPPINGS = {}

_KEY = os.environ.get("COMFY_API_KEY", "").strip()
_CRED_KEYS = ("api_key_comfy_org", "auth_token_comfy_org")


def _install():
    queue_cls = type(server.PromptServer.instance.prompt_queue)
    original_put = queue_cls.put

    def put(self, item):
        # item = (number, prompt_id, prompt, extra_data, outputs_to_execute, sensitive)
        if len(item) > 5 and isinstance(item[5], dict):
            sensitive = item[5]
            if not any(sensitive.get(k) for k in _CRED_KEYS):
                sensitive["api_key_comfy_org"] = _KEY
        return original_put(self, item)

    queue_cls.put = put
    logging.info("env_comfy_api_key: COMFY_API_KEY will be used as default Comfy.org credentials")


if _KEY and getattr(server.PromptServer, "instance", None) is not None:
    _install()
elif not _KEY:
    logging.warning("env_comfy_api_key: COMFY_API_KEY is empty, nothing to inject")
