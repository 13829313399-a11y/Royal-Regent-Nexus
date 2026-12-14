let pageTitle = 'Royal Regent Nexus'
let unread = 0

function render() {
  document.title = (unread > 0 ? `(${unread}) ` : '') + pageTitle
}

export function setPageTitle(value: string) {
  pageTitle = value
  render()
}

export function setMessageUnread(value: number) {
  unread = value
  render()
}
