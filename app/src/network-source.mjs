// Canonical SMB addresses are portable between Windows and Linux.
export function smbSource(value, username, domain = '') {
  if (typeof value !== 'string' || /[\0\r\n]/.test(value)) throw new Error('Enter an SMB share path.');
  let address = value.trim();
  if (address.startsWith('\\\\')) {
    const [host, ...segments] = address.slice(2).split('\\');
    address = `smb://${host}/${segments.map(encodeURIComponent).join('/')}`;
  }
  if (!/^smb:\/\//i.test(address)) throw new Error('Use \\\\server\\share\\folder or smb://server/share/folder.');
  // Check before URL normalization, which would silently remove parent segments.
  const rawParts = address.replace(/^smb:\/\/[^/]+\/?/i, '').split('/');
  let parts;
  try { parts = rawParts.filter(Boolean).map(p => decodeURIComponent(p)); }
  catch { throw new Error('The share path contains invalid escaping.'); }
  if (parts.some(p => p === '.' || p === '..' || /[\\/\0\r\n]/.test(p))) throw new Error('Use a share path without parent-directory segments.');
  let url;
  try { url = new URL(address); } catch { throw new Error('Enter a valid SMB server and share.'); }
  if (url.username || url.password || url.search || url.hash) throw new Error('Enter credentials in the username/password fields, not in the share URL.');
  const port = url.port ? Number(url.port) : 445;
  if (!url.hostname || !parts.length || !Number.isInteger(port) || port < 1 || port > 65535) throw new Error('Enter a valid SMB server, port, and share.');
  if (typeof username !== 'string' || !username.trim() || /[\0\r\n]/.test(username)) throw new Error('Enter a username (use guest for a guest account).');
  if (typeof domain !== 'string' || /[\0\r\n]/.test(domain)) throw new Error('Enter a valid domain or leave it empty.');
  username = username.trim(); domain = domain.trim();
  if (username.includes('\\')) {
    const split = username.split('\\');
    if (split.length !== 2 || !split[0] || !split[1] || (domain && domain.toLowerCase() !== split[0].toLowerCase())) throw new Error('Use DOMAIN\\username or a separate domain field.');
    [domain, username] = split;
  }
  const host = url.hostname.toLowerCase();
  return { type: 'smb', path: `smb://${host}${port === 445 ? '' : `:${port}`}/${parts.map(encodeURIComponent).join('/')}`,
    connection: { host: host.replace(/^\[|\]$/g, ''), port, share: parts[0], folder: parts.slice(1).join('/') }, username, domain };
}

export function validatePassword(password) {
  if (typeof password !== 'string' || /[\0\r\n]/.test(password)) throw new Error('Enter a password without line breaks. An empty password is allowed for guest accounts.');
  return password; // Passwords are deliberately never trimmed.
}

export function safeRelative(value) {
  return typeof value === 'string' && value.length > 0 && !value.startsWith('/') && !/[\\\0\r\n]/.test(value)
    && value.split('/').every(part => part && part !== '.' && part !== '..');
}
