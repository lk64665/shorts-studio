const {test}=require('node:test');const assert=require('node:assert/strict');
process.env.SESSION_KEY='ab'.repeat(32);process.env.WORKER_REPO_ID='123';process.env.WORKER_OWNER_ID='45';process.env.WORKER_REPO='owner/studio';
const S=require('../lib/security');
test('encrypted tokens round-trip and detect tampering',()=>{const v=S.seal({refresh_token:'test-secret'});assert(!v.includes('test-secret'));assert.equal(S.open(v).refresh_token,'test-secret');assert.throws(()=>S.open(v.slice(0,10)+'x'+v.slice(11)))});
test('worker trust rejects forks, PRs, other branches and workflows',()=>{const p={repository_id:'123',repository_owner_id:'45',ref:'refs/heads/main',event_name:'schedule',workflow_ref:'owner/studio/.github/workflows/publish.yml@refs/heads/main'};assert(S.validWorkerClaims(p));for(const [key,value] of Object.entries({repository_id:'789',repository_owner_id:'other',ref:'refs/heads/dev',event_name:'pull_request',workflow_ref:'owner/studio/.github/workflows/evil.yml@refs/heads/main'})){assert.equal(S.validWorkerClaims({...p,[key]:value}),false)}});
test('expired and invalid sessions are rejected',()=>{assert.equal(S.session({headers:{cookie:'studio='+S.seal({exp:1})}}),null);assert.equal(S.session({headers:{cookie:'studio=bad'}}),null);assert(S.session({headers:{cookie:'studio='+S.seal({exp:Date.now()+10000})}}))});

test('dashboard OAuth pin permits verified alternate Google identity only for the exact channel',()=>{
 const pinned='UC'+'a'.repeat(22), other='UC'+'b'.repeat(22);
 const a={id:pinned,snippet:{title:'Target'}}, b={id:other,snippet:{title:'Other'}};
 const alternate={email:'different@example.test',email_verified:true};
 const policy={ownerEmail:'owner@example.test',expectedChannelId:pinned};
 assert.equal(S.selectOAuthChannel(alternate,[a],policy),a);
 assert.throws(()=>S.selectOAuthChannel(alternate,[b],policy),/configured/);
 assert.throws(()=>S.selectOAuthChannel(alternate,[a,b],policy),/Select one/);
 assert.throws(()=>S.selectOAuthChannel({...alternate,email_verified:false},[a],policy),/verify/);
 assert.throws(()=>S.selectOAuthChannel(alternate,[a],{ownerEmail:'owner@example.test'}),/owner/);
 assert.throws(()=>S.selectOAuthChannel(alternate,[a],{...policy,expectedChannelId:'invalid'}),/invalid/);
});
