'use strict';

function consoleTrace({write = console.log, time = () => new Date().toLocaleTimeString('en-US')} = {}) {
  let previous;
  function line(message) { write('['+time()+'] '+message); }
  function sample(s) {
    const quietAtThreshold = Boolean(s.monitoring && s.quietObserved && s.quietMs >= s.inactivitySeconds * 1000);
    if (!previous || s.monitoring !== previous.monitoring || s.target.origin !== previous.route) {
      line(s.monitoring ? 'Monitoring started: ChatGPT '+(s.target.origin === 'app' ? 'app' : 'web')+'.' : 'Monitoring stopped.');
    }
    if (s.monitoring) {
      if (!previous?.monitoring || s.bridgeConnected !== previous.bridgeConnected) line('Nexus '+(s.bridgeConnected ? 'connected.' : 'not connected.'));
      if ((!previous?.monitoring && s.exactTargetSelected) || (previous?.monitoring && s.exactTargetSelected !== previous.exactTargetSelected)) {
        line(s.exactTargetSelected ? 'Exact Nova tab matched.' : 'Exact Nova tab no longer verified.');
      }
      if (!previous?.monitoring || s.state !== previous.state || s.reason !== previous.reason) line('Activity: '+s.state+'. '+s.reason);
      if (quietAtThreshold && !previous?.quietAtThreshold && !s.primed) {
        line('Quiet reached '+s.inactivitySeconds+'s, but inactivity is not verified. No message sent.');
      }
      if (s.primed && !previous?.primed) line('Inactivity threshold reached. Automatic sending is off.');
    }
    previous = {monitoring:s.monitoring, route:s.target.origin, bridgeConnected:s.bridgeConnected,
      exactTargetSelected:s.exactTargetSelected, state:s.state, reason:s.reason, quietAtThreshold, primed:s.primed};
  }
  return {line, sample};
}
module.exports = {consoleTrace};
