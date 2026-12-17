# LiteLLM proxy config for the recipe in examples/gateway_in_front_of_litellm.sh: one model, forwarding to OpenAI.
#
# Run it with:  litellm --config examples/litellm_proxy.yaml --port 4000
# The recipe puts BlackBox in front of this proxy, so the gateway's `--upstream litellm=http://127.0.0.1:4000@/litellm`
# route forwards the OpenAI-shaped request to the same path on the LiteLLM listener, unchanged.
model_list:
  - model_name: gpt-4o-mini
    litellm_params:
      model: openai/gpt-4o-mini
      api_key: os.environ/OPENAI_API_KEY

litellm_settings:
  drop_params: true
