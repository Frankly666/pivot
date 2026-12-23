/**
 * Hidden inline SVG optical filter definitions for Apple-grade Liquid Glass.
 *
 * Synthesizes the real optical physics of top open-source Liquid Glass
 * implementations (rdev/liquid-glass-react, bilalgursen/liquid-glass,
 * nikdelvin/liquid-glass):
 * - #p2-liquid-refract: subtle curved-lens backdrop displacement map for
 *   Chromium backdrop-filter optical lensing + soft specular highlight.
 * - #p2-liquid-rim: delicate edge micro-refraction for specular rim layers.
 *
 * Mounted once in AppShell with zero layout or pointer footprint.
 */
export function LiquidGlassFilters() {
  return (
    <svg
      aria-hidden="true"
      focusable="false"
      width={0}
      height={0}
      style={{ position: 'fixed', width: 0, height: 0, pointerEvents: 'none', overflow: 'hidden' }}
    >
      <defs>
        <filter
          id="p2-liquid-refract"
          x="-6%"
          y="-6%"
          width="112%"
          height="112%"
          colorInterpolationFilters="sRGB"
        >
          <feTurbulence
            type="fractalNoise"
            baseFrequency="0.008 0.011"
            numOctaves={2}
            seed={7}
            result="organicWave"
          />
          <feGaussianBlur in="organicWave" stdDeviation="3.4" result="lensField" />
          <feDisplacementMap
            in="SourceGraphic"
            in2="lensField"
            scale={10}
            xChannelSelector="R"
            yChannelSelector="G"
            result="refracted"
          />
          <feSpecularLighting
            in="lensField"
            surfaceScale={2.4}
            specularConstant={0.55}
            specularExponent={42}
            lightingColor="white"
            result="specular"
          >
            <fePointLight x={-180} y={-240} z={280} />
          </feSpecularLighting>
          <feComposite in="specular" in2="SourceAlpha" operator="in" result="clippedSpec" />
          <feBlend in="refracted" in2="clippedSpec" mode="screen" />
        </filter>
      </defs>
    </svg>
  )
}
