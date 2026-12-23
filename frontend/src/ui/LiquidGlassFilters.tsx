/**
 * Hidden inline SVG optical filter definitions for Liquid Glass surfaces.
 *
 * Inspired by the highest-starred open-source Liquid Glass implementations
 * (rdev/liquid-glass-react, nikdelvin/liquid-glass, bilalgursen/liquid-glass):
 * low-frequency organic turbulence smoothed through Gaussian blur drives a
 * gentle edge-refraction displacement map paired with directional specular
 * lighting. Mounted once in AppShell with zero layout or hit-test footprint.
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
          id="p2-liquid-lens"
          x="-8%"
          y="-8%"
          width="116%"
          height="116%"
          colorInterpolationFilters="sRGB"
        >
          <feTurbulence
            type="fractalNoise"
            baseFrequency="0.012 0.014"
            numOctaves={2}
            seed={11}
            result="liquidNoise"
          />
          <feGaussianBlur in="liquidNoise" stdDeviation="2.6" result="softLensMap" />
          <feDisplacementMap
            in="SourceGraphic"
            in2="softLensMap"
            scale={14}
            xChannelSelector="R"
            yChannelSelector="G"
            result="refracted"
          />
          <feSpecularLighting
            in="softLensMap"
            surfaceScale={2.2}
            specularConstant={0.65}
            specularExponent={32}
            lightingColor="white"
            result="specular"
          >
            <fePointLight x={-160} y={-220} z={260} />
          </feSpecularLighting>
          <feComposite in="specular" in2="SourceAlpha" operator="in" result="clippedSpec" />
          <feBlend in="refracted" in2="clippedSpec" mode="screen" />
        </filter>
      </defs>
    </svg>
  )
}
