import asyncio, json
from dataclasses import asdict, is_dataclass
from ai_functions import ai_function
from ai_functions.testing import RuntimeHarness, ScriptedModel, Turn

async def main():
    model = ScriptedModel([Turn(text='{"amount_cents":"bad"}'), Turn(text='{"amount_cents":-3155}')])
    checks=[]
    def schema(answer, amount):
        checks.append({'answer':answer, 'input':amount})
        assert type(json.loads(answer)['amount_cents']) is int
    @ai_function(model=model, structured_output=False, coordinator_tools_enabled=False,
                 callback_handler=None, post_conditions=[schema], max_attempts=1)
    def normalize(amount: str) -> str:
        return f'Normalize {amount}. Return JSON with amount_cents.'
    async with RuntimeHarness() as h:
        handle = await h.spawn(normalize, thread_name='normalizer')
        result = await handle.run(amount='(31.55)')
        events = await h.events(handle.id)
        def serial(x):
            if hasattr(x, 'model_dump'): return x.model_dump(mode='json')
            if is_dataclass(x): return asdict(x)
            if hasattr(x,'value'): return x.value
            return str(x)
        evidence={'result':result,'remaining_turns':model.remaining_turns,'checker_calls':checks,'events':events}
        open('results/sdk_smoke.json','w').write(json.dumps(evidence,default=serial,indent=2))
        print(json.dumps({'result':result,'remaining_turns':model.remaining_turns,'checker_calls':len(checks),'events':len(events)}))

if __name__=='__main__': asyncio.run(main())
