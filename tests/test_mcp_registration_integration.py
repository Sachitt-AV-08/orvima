"""End-to-end MCP registration integration tests (no stdio/async loop required)."""

from orvima.agent import SessionStore
from orvima.mcp_server import (
    register_tools,
    register_mail_tools,
    register_module_tools,
    register_prompts,
    register_resources,
)


def test_production_registration_paths_all_succeed():
    sess = SessionStore().create(mode="demo")
    try:
        server = None
        from orvima.mcp_server import _server_class

        server = _server_class()("orvima-integration")
        assert register_tools(server, sess) is not None
        assert register_mail_tools(server) is not None
        from orvima import (
            whatsapp, voice, voice_call, media, compute, gate, router, vision, tool_annotations
        )
        module_groups = (
            ("whatsapp", whatsapp.WHATSAPP_TOOLS),
            ("media", media.MEDIA_TOOLS),
            ("compute", compute.COMPUTE_TOOLS),
            ("gate", gate.GATE_TOOLS),
            ("router", router.ROUTER_TOOLS),
            ("vision", vision.VISION_TOOLS_SIMPLE),
        )
        for _, mod_tools in module_groups:
            assert register_module_tools(server, mod_tools) is not None
        # Registering prompts and resources must remain non-fatal.
        register_prompts(server)
        register_resources(server, sess)
    finally:
        sess.close()
