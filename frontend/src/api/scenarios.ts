import { sample, type SymptomInput } from './client'
import presets from './scenarios.json'

type Scenario = SymptomInput & { id: string; title: string; observations: Record<string, string | undefined> }
export const scenarios: Scenario[] = [
  ...presets,
  { ...sample, id: 'checkout', title: 'Original checkout · auth pool and Redis', observations: {} },
]

export function matchingScenario(input: SymptomInput) {
  return scenarios.find(s => s.service === input.service && s.symptoms === input.symptoms && s.logs === input.logs)
}
