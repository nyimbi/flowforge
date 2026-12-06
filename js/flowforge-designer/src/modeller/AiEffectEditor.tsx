/** Real ai_call effect editor (M7 U7-8). */

import { type JSX } from "react";

import {
	parseOutputSchema,
	placeholderNames,
	validateEffect,
	type AiCallEffect,
} from "./aiCallEditor.js";

export interface AiEffectEditorProps {
	effect: AiCallEffect;
	allowList: string[];
	onChange: (next: AiCallEffect) => void;
}

export const AiEffectEditor = ({
	effect,
	allowList,
	onChange,
}: AiEffectEditorProps): JSX.Element => {
	const errors = validateEffect(effect, allowList);
	const update = <K extends keyof AiCallEffect>(key: K, value: AiCallEffect[K]) =>
		onChange({ ...effect, [key]: value });

	return (
		<section aria-label="AI call effect" style={{ display: "grid", gap: 8 }}>
			<label htmlFor="ai-model">Model</label>
			<select
				id="ai-model"
				value={effect.model}
				onChange={(event) => update("model", event.target.value)}
			>
				{allowList.map((model) => (
					<option key={model} value={model}>{model}</option>
				))}
			</select>

			<label htmlFor="ai-prompt">Prompt template</label>
			<textarea
				id="ai-prompt"
				value={effect.prompt_template}
				onChange={(event) => update("prompt_template", event.target.value)}
			/>
			<span role="status" aria-label="placeholders">
				{placeholderNames(effect.prompt_template).join(", ") || "no placeholders"}
			</span>

			<fieldset>
				<legend>Inputs</legend>
				{Object.entries(effect.inputs).map(([name, path], index) => (
					<div key={`${name}-${index}`}>
						<label htmlFor={`ai-input-name-${index}`}>Name</label>
						<input
							id={`ai-input-name-${index}`}
							value={name}
							onChange={(event) => {
								const inputs = { ...effect.inputs };
								delete inputs[name];
								inputs[event.target.value] = path;
								update("inputs", inputs);
							}}
						/>
						<label htmlFor={`ai-input-path-${index}`}>Context path</label>
						<input
							id={`ai-input-path-${index}`}
							value={path}
							onChange={(event) => update("inputs", { ...effect.inputs, [name]: event.target.value })}
						/>
					</div>
				))}
				<button
					type="button"
					onClick={() => update("inputs", { ...effect.inputs, "": "context." })}
				>
					Add input
				</button>
			</fieldset>

			<label htmlFor="ai-schema">Output JSON Schema</label>
			<textarea
				id="ai-schema"
				value={effect.output_schema}
				onChange={(event) => update("output_schema", event.target.value)}
			/>
			<span role="status" aria-label="schema status">
				{parseOutputSchema(effect.output_schema).ok ? "schema parsed" : "schema invalid"}
			</span>

			<label htmlFor="ai-cost">Cost cap (USD)</label>
			<input
				id="ai-cost"
				type="number"
				step="0.01"
				value={effect.max_cost_usd}
				onChange={(event) => update("max_cost_usd", Number(event.target.value))}
			/>
			<label htmlFor="ai-timeout">Timeout (seconds)</label>
			<input
				id="ai-timeout"
				type="number"
				value={effect.timeout_seconds}
				onChange={(event) => update("timeout_seconds", Number(event.target.value))}
			/>
			<label htmlFor="ai-retries">Retries</label>
			<input
				id="ai-retries"
				type="number"
				value={effect.retries}
				onChange={(event) => update("retries", Number(event.target.value))}
			/>
			<label htmlFor="ai-review">
				<input
					id="ai-review"
					type="checkbox"
					checked={effect.review}
					onChange={(event) => update("review", event.target.checked)}
				/>
				Require human review
			</label>

			{errors.length > 0 ? (
				<ul role="alert">
					{errors.map((error) => <li key={error}>{error}</li>)}
				</ul>
			) : (
				<span role="status">valid</span>
			)}
		</section>
	);
};
