# Inbound call

1. Where people call into the agents
2. Ideal for FSM-based agent
    1. Best for production use
    2. With control, strictness, predictability built into the agent
    3. In reality, there are many situations where users may try to break the agent. If situations are not handled properly, it may incur huge losses to the business.
    4. Enforce scope over randomness
3. Think about what state agents can be in. Define allowed transitions. Anything outside of that is not allowed

# Outbound call

1. Where agents reach out to people
2. Agent is assigned with a task and a list of people to call. 

# Always on call

1. Where user and agents are always in conversation, whether they are speaking or not

# Ref

https://medium.com/@ashishkumar_81395/the-real-brain-of-voice-ai-is-not-llms-its-call-flow-engines-and-intent-routers-6f8010d3fb9d
https://medium.com/@ashishkumar_81395/designing-a-finite-state-machine-fsm-for-inbound-voice-ai-e67502c51bfa

https://medium.com/@ashishkumar_81395/voice-ai-is-really-ivr-2-0-and-thats-a-good-thing-4454148ad16f

1. Fair if you are targeting businesses. They need a system they can trust and 100% knowing it won't go wrong.
   1. Anything goes wrong incurs losses.
   2. Losses are not good for compounding effect
2. 


# Consideration

1. Who is picking up the call?
   1. Adult, kid, or seniors?
   2. STT may need to adapt to different dialects, age groups etc.
   3. 