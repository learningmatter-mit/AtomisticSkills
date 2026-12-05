"""
Test that every pretrained model published for MatGL loads through the
matgl MCP server's wrapper, which allowlists checkpoint types.

Run in: venv/run mlip python -m pytest tests/matgl/test_matgl_load_all_models.py
"""

import pytest
from huggingface_hub import HfApi

from src.utils.mlips.matgl.matgl_wrapper import MatGLWrapper


# The organization also publishes checkpoints for other libraries. Select by
# the declared library so broken checkpoints advertised for MatGL still fail.
ALL_MODELS = sorted(
    model.id.split("/", 1)[1]
    for model in HfApi().list_models(author="materialyze", expand=["library_name"])
    if model.library_name == "matgl"
)
if not ALL_MODELS:
    raise RuntimeError("No MatGL models found in the materialyze Hugging Face catalog")


@pytest.mark.parametrize("model_name", ALL_MODELS)
def test_load_pretrained_model(model_name):
    """Verify every pretrained model can be loaded without error."""
    wrapper = MatGLWrapper(model_name=model_name, device="cpu")
    wrapper.load()
    model = wrapper.model
    assert model is not None, f"load_model('{model_name}') returned None"
    n_params = sum(p.numel() for p in model.parameters())
    assert n_params > 0, f"Model '{model_name}' has no parameters"
