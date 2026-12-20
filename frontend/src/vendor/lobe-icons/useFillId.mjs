import { useId, useMemo } from "react";
import { kebabCase } from "es-toolkit";
//#region src/hooks/useFillId.ts
const useFillId = (namespace) => {
	const uniqueId = useId();
	const id = `lobe-icons-${kebabCase(namespace)}-${uniqueId}`;
	return useMemo(() => ({
		fill: `url(#${id})`,
		id
	}), [namespace]);
};
const useFillIds = (namespace, length) => {
	const uniqueId = useId();
	return useMemo(() => {
		return Array.from({ length }, (_, i) => {
			const id = `lobe-icons-${kebabCase(namespace)}-${i}-${uniqueId}`;
			return {
				fill: `url(#${id})`,
				id
			};
		});
	}, [
		namespace,
		length,
		uniqueId
	]);
};
//#endregion
export { useFillId, useFillIds };

