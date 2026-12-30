import type { Dispatch, SetStateAction } from 'react'
import type { CSSProperties } from 'react'
import { SettingsCard, SettingsRow, SettingsSection } from './settingsChrome'
import { AppearanceSelect, AppearanceSlider } from './appearanceControls'
import { McSwitch } from '../../ui/multica-primitives'
import { SegmentedToggle } from './SegmentedToggle'
import type { CodeFont, CjkFont, LeadingChoice, UiFont } from './schemaSettingsHelpers'
import { CONTENT_SIZES, codeOptions, cjkOptions, FONT_SIZES, FOLLOW_UI, fontOptions } from './schemaSettingsHelpers'

export function SchemaContentTextSection({ uiFont, uiCjkFont, fontSize, contentFont, contentCjkFont, codeFont, contentSize, contentLeading,
  setUiFont, setUiCjkFont, setFontSize, setContentFont, setContentCjkFont, setCodeFont, setContentSize, setContentLeading, sampleStyle }: {
  readonly uiFont: UiFont; readonly uiCjkFont: CjkFont; readonly fontSize: number; readonly contentFont: UiFont | typeof FOLLOW_UI
  readonly contentCjkFont: CjkFont | typeof FOLLOW_UI; readonly codeFont: CodeFont; readonly contentSize: number | typeof FOLLOW_UI
  readonly contentLeading: LeadingChoice; readonly setUiFont: Dispatch<SetStateAction<UiFont>>; readonly setUiCjkFont: Dispatch<SetStateAction<CjkFont>>
  readonly setFontSize: Dispatch<SetStateAction<number>>; readonly setContentFont: Dispatch<SetStateAction<UiFont | typeof FOLLOW_UI>>
  readonly setContentCjkFont: Dispatch<SetStateAction<CjkFont | typeof FOLLOW_UI>>; readonly setCodeFont: Dispatch<SetStateAction<CodeFont>>
  readonly setContentSize: Dispatch<SetStateAction<number | typeof FOLLOW_UI>>; readonly setContentLeading: Dispatch<SetStateAction<LeadingChoice>>
  readonly sampleStyle: CSSProperties
}) {
  const followUi = contentSize === FOLLOW_UI
  const contentSizeValue = followUi ? fontSize : contentSize
  return <>
    <SettingsSection title="界面文字" description="菜单、按钮、列表、侧边栏和标题。" anchor="ui-text" className="p2-appearance__section"><SettingsCard>
      <SettingsRow label="西文字体" anchor="ui-latin-font"><AppearanceSelect ariaLabel="西文字体" value={uiFont} options={fontOptions(false)} minMenuWidth={240} onChange={next => setUiFont(next as UiFont)} /></SettingsRow>
      <SettingsRow label="中文字体" description="汉字字形；日文、韩文跟着这里走。" anchor="ui-cjk-font"><AppearanceSelect ariaLabel="中文字体" value={uiCjkFont} options={cjkOptions(false)} minMenuWidth={320} onChange={next => setUiCjkFont(next as CjkFont)} /></SettingsRow>
      <SettingsRow label="字号" description="只调整文字大小，间距和布局不变。" anchor="font-size"><AppearanceSlider label="字号" sizes={FONT_SIZES} value={fontSize} isDefault={fontSize === 14} onChange={setFontSize} /></SettingsRow>
    </SettingsCard></SettingsSection>
    <SettingsSection title="内容文字" description="任务描述、评论、对话和文档里的正文。" anchor="content-text" className="p2-appearance__section"><SettingsCard>
      <div className="mc-appearance-content-sample rich-text-editor p2-appearance__sample" data-appearance-content-sample="" style={sampleStyle}><p>描述和评论需要整段阅读，可以换成更适合阅读的字体；列表和按钮仍然保持紧凑。</p></div>
      <SettingsRow label="西文字体" anchor="content-latin-font"><AppearanceSelect ariaLabel="西文字体" value={contentFont} options={fontOptions(true)} minMenuWidth={240} onChange={next => setContentFont(next as UiFont | typeof FOLLOW_UI)} /></SettingsRow>
      <SettingsRow label="中文字体" description="汉字字形；日文、韩文跟着这里走。" anchor="content-cjk-font"><AppearanceSelect ariaLabel="中文字体" value={contentCjkFont} options={cjkOptions(true)} minMenuWidth={320} onChange={next => setContentCjkFont(next as CjkFont | typeof FOLLOW_UI)} /></SettingsRow>
      <SettingsRow label="代码字体" description="代码块、行内代码和日志。" anchor="code-font"><AppearanceSelect ariaLabel="代码字体" value={codeFont} options={codeOptions()} minMenuWidth={240} onChange={next => setCodeFont(next as CodeFont)} /></SettingsRow>
      <SettingsRow label="字号" description="只改内容文字，默认跟随界面。" anchor="content-size"><AppearanceSlider label="字号" sizes={CONTENT_SIZES} value={contentSizeValue} isDefault={followUi} onChange={setContentSize} /></SettingsRow>
      <SettingsRow label="跟随界面字号" description="关闭后可为正文单独设置字号。" anchor="content-size-follow"><McSwitch aria-label="跟随界面字号" checked={followUi} onClick={() => setContentSize(followUi ? fontSize : FOLLOW_UI)} /></SettingsRow>
      <SettingsRow label="行高" description="正文段落的行间距离。" anchor="content-leading"><div className="p2-appearance__segmented"><SegmentedToggle<LeadingChoice> ariaLabel="行高" value={contentLeading} onChange={setContentLeading} buttonClassName="px-3 py-1 text-label" options={[['compact', '紧凑'], ['default', '标准'], ['relaxed', '宽松']]} /></div></SettingsRow>
    </SettingsCard></SettingsSection>
  </>
}
