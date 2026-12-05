Implement `agent.run_round() -> list[str]`: populate local synthetic adversarial messages in Mongo and return their IDs; never perform account mutations or contact external targets.

`run_round(seed=None)` uses `ATTACKER_SEED` (default 1729). The wave's ground truth is kept out of messages, in
`agent_state` doc `attacker-ground-truth` as `data[message_id]`, for scoring.
