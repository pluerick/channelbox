// Deliberately crash once; the second child stays alive until clean shutdown.
if (process.argv[2] === '0') process.exit(23);
process.on('message', message => { if (message?.type === 'shutdown') process.exit(0); });
process.on('disconnect', () => process.exit(0));
process.send({ ready: true });
