import MarkdownIt from 'markdown-it'

// The text comes from a model that reads SAP data: no raw HTML, and no images, which would call their address on their own.
const md = new MarkdownIt({ html: false, breaks: true }).disable('image')
const open = md.renderer.rules.link_open
md.renderer.rules.link_open = (tokens, i, options, env, self) => {
  tokens[i].attrSet('target', '_blank')
  tokens[i].attrSet('rel', 'noopener noreferrer')
  return open ? open(tokens, i, options, env, self) : self.renderToken(tokens, i, options)
}

export const markdown = (text: string): string => md.render(text)
