- Call third-party functionality only through the facade modules listed in your brief's contracts;
  never use a facade-only crate directly (verify rejects it).
- Match Python output formatting exactly where it is observable (bridge rules › Behaviour).
- Facade modules: implement exactly the surface in the spec; hide the gaps it lists; read base URLs and
  keys from the env vars it names.
