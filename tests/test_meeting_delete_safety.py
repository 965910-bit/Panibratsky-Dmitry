import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class MeetingDeletionTests(unittest.TestCase):
    def test_deletion_against_snapshot_and_unique_identifier(self):
        script = r'''
const fs = require('fs'), vm = require('vm'), assert = require('assert/strict');
const page = fs.readFileSync('scm-platform/meetings-list.html','utf8');
const fn = page.match(/    function deleteMeeting\(id, branchId, snapshot\) \{[\s\S]*?\n    \}/)[0];
let data = new Map(), messages = [], writes = 0, refresh = 0, yes = true;
const localStorage = { getItem:k=>data.has(k)?data.get(k):null, setItem:(k,v)=>{writes++;data.set(k,v)} };
const context = {localStorage, alert:s=>messages.push(s), confirm:()=>yes, getCurrentBranch:()=>data.get('branch'), loadMeetings:()=>refresh++};
vm.createContext(context); vm.runInContext(fn,context);
const key='meeting_protocols_one', snapshot=JSON.stringify([{id:'a'},{id:'b'}]);
data.set('branch','one');data.set(key,snapshot);data.set('tasks_registry_one','untouched');
context.deleteMeeting('a','one',snapshot);assert.equal(data.get(key),'[{"id":"b"}]');assert.equal(data.get('tasks_registry_one'),'untouched');assert.equal(refresh,1);
data.set(key,snapshot); writes=0; yes=false;context.deleteMeeting('a','one',snapshot);assert.equal(writes,0);yes=true;
data.set(key,JSON.stringify([{id:'a',changed:true},{id:'b'}])); context.deleteMeeting('a','one',snapshot);assert.equal(writes,0);assert.match(messages.at(-1),/изменились/);
data.set(key,snapshot); data.set('branch','two');context.deleteMeeting('a','one',snapshot);assert.equal(writes,0);
data.set('branch','one'); const dup='[{"id":"a"},{"id":"a"}]';data.set(key,dup);context.deleteMeeting('a','one',dup);assert.equal(writes,0);assert.match(messages.at(-1),/повторяется/);
context.deleteMeeting('', 'one',dup);assert.equal(writes,0);
context.deleteMeeting('missing','one',dup);assert.equal(writes,0);
localStorage.setItem=()=>{throw new Error('quota')};data.set(key,snapshot);context.deleteMeeting('a','one',snapshot);assert.equal(data.get(key),snapshot);assert.match(messages.at(-1),/Проверьте реестр/);
'''
        subprocess.run(['node', '-e', script], cwd=ROOT, check=True)


if __name__ == '__main__':
    unittest.main()
