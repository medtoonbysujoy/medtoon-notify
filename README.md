# MedToon নোটিফিকেশন অটোমেশন

প্রতি ১০ মিনিটে GitHub নিজে নিজে চেক করে: MedToon YouTube চ্যানেলে নতুন ভিডিও এসেছে কিনা, আর ওয়েবসাইটে নতুন আর্টিকেল এসেছে কিনা। নতুন কিছু পেলেই সবার ফোনে পুশ নোটিফিকেশন যাবে, চাপ দিলে সরাসরি ওই ভিডিও/আর্টিকেল খুলবে। কারো হাতে কিছু করতে হবে না।

## সেটআপ (একবারই)

১. GitHub-এ নতুন **public** রিপো বানান (যেমন `medtoon-notify`)।
   - কেন public? Public রিপোতে GitHub Actions সম্পূর্ণ ফ্রি ও সীমাহীন। Private রিপোতে মাসে মাত্র ২০০০ মিনিট ফ্রি, কিন্তু ১০ মিনিট পরপর চেক মানে মাসে প্রায় ৪৩২০ বার রান — private-এ ফ্রি সীমা শেষ হয়ে যাবে।
   - Public হলেও সমস্যা নেই: কোড আর `state.json`-এ কোনো গোপন তথ্য নেই। আসল চাবি (Firebase service account) থাকে GitHub Secret-এ, সেটা কেউ দেখতে পায় না।

২. এই ফোল্ডারের সব ফাইল রিপোতে আপলোড করুন (`notify.py`, `state.json`, `.github/workflows/notify.yml`, এই README)।

৩. Firebase Console → Project settings → Service accounts → **Generate new private key** দিয়ে JSON ফাইলটা ডাউনলোড করুন।

৪. GitHub রিপো → Settings → Secrets and variables → Actions → **New repository secret**:
   - Name: `FIREBASE_SERVICE_ACCOUNT`
   - Value: ডাউনলোড করা JSON ফাইলের পুরো লেখাটা পেস্ট করুন।

৫. রিপোর **Actions** ট্যাবে গিয়ে workflow চালু আছে কিনা দেখুন। চাইলে "Run workflow" চেপে একবার হাতে চালিয়ে পরীক্ষা করুন — নতুন কিছু না থাকলে কোনো নোটিফিকেশন যাবে না, শুধু লগে দেখাবে।

## কীভাবে কাজ করে

- `notify.py` YouTube-এর RSS ফিড আর সাইটের `sitemap.xml` পড়ে।
- `state.json`-এ মনে রাখে সর্বশেষ কোন ভিডিও আর কোন আর্টিকেলগুলোর নোটিফিকেশন গেছে; প্রতিবার রানের পর GitHub নিজেই ফাইলটা আপডেট করে কমিট করে দেয়।
- নতুন ভিডিও/আর্টিকেল পেলে Firebase Cloud Messaging (topic `medtoon_all`) দিয়ে নোটিফিকেশন পাঠায়, সঙ্গে সরাসরি লিংক (`url`) থাকে।
- প্রথম রানে শুধু বর্তমান অবস্থা রেকর্ড করে, কিছু পাঠায় না — তাই পুরনো ভিডিওর নোটিফিকেশন হঠাৎ যাবে না। `state.json` আগেই বর্তমান অবস্থা দিয়ে সাজানো আছে।
