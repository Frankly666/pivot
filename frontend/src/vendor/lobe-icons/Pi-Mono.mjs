"use client";
import "../../../node_modules/@lobehub/icons/es/Pi/style.mjs";
import { memo } from "react";
import { jsx, jsxs } from "react/jsx-runtime";
//#region src/Pi/components/Mono.tsx
const Icon = memo(({ size = "1em", style, ...rest }) => {
	return /* @__PURE__ */ jsxs("svg", {
		fill: "currentColor",
		fillRule: "evenodd",
		height: size,
		style: {
			flex: "none",
			lineHeight: 1,
			...style
		},
		viewBox: "0 0 24 24",
		width: size,
		xmlns: "http://www.w3.org/2000/svg",
		...rest,
		children: [
			/* @__PURE__ */ jsx("title", { children: "Pi" }),
			/* @__PURE__ */ jsx("path", {
				clipRule: "evenodd",
				d: "M1 1h16.5v11H12v5.5H6.5V23H1V1zm5.5 5.5V12H12V6.5H6.5z"
			}),
			/* @__PURE__ */ jsx("path", { d: "M17.5 12H23v11h-5.5V12z" })
		]
	});
});
//#endregion
export { Icon as default };

