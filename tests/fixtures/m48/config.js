/* MagicMirror² Config Sample
 *
 * By Michael Teeuw https://michaelteeuw.nl
 * MIT Licensed.
 *
 * For more information on how you can configure this file
 * see https://docs.magicmirror.builders/configuration/introduction.html
 * and https://docs.magicmirror.builders/modules/configuration.html
 *
 * You can use environment variables using a `config.js.template` file instead of `config.js`
 * which will be converted to `config.js` while starting. For more information
 * see https://docs.magicmirror.builders/configuration/introduction.html#enviromnent-variables
 */
let config = {
	address: "0.0.0.0",	// Address to listen on, can be:
							// - "localhost", "127.0.0.1", "::1" to listen on loopback interface
							// - another specific IPv4/6 to listen on a specific interface
							// - "0.0.0.0", "::" to listen on any interface
							// Default, when address config is left out or empty, is "localhost"
	port: 8080,
	basePath: "/",	// The URL path where MagicMirror² is hosted. If you are using a Reverse proxy
									// you must set the sub path here. basePath must end with a /
	ipWhitelist: [],	// Set [] to allow all IP addresses
									// or add a specific IPv4 of 192.168.1.5 :
									// ["127.0.0.1", "::ffff:127.0.0.1", "::1", "::ffff:192.168.1.5"],
									// or IPv4 range of 192.168.3.0 --> 192.168.3.15 use CIDR format :
									// ["127.0.0.1", "::ffff:127.0.0.1", "::1", "::ffff:192.168.3.0/28"],

	useHttps: false,			// Support HTTPS or not, default "false" will use HTTP
	httpsPrivateKey: "",	// HTTPS private key path, only require when useHttps is true
	httpsCertificate: "",	// HTTPS Certificate path, only require when useHttps is true

	language: "en",
	locale: "en-US",   // this variable is provided as a consistent location
			   // it is currently only used by 3rd party modules. no MagicMirror code uses this value
			   // as we have no usage, we  have no constraints on what this field holds
			   // see https://en.wikipedia.org/wiki/Locale_(computer_software) for the possibilities

	logLevel: ["INFO", "LOG", "WARN", "ERROR"], // Add "DEBUG" for even more logging
	timeFormat: 12,
	units: "imperial",

	modules: [
		{
			module: "alert",
		},
		{
			module: "updatenotification",
			position: "top_bar"
		},
		{
			module: "clock",
			position: "top_left",
			config: {
				displaySeconds: false,
				showPeriodUpper: true,
				showWeek: false,
				dateFormat: "dddd, MMMM D",
			}
		},
		{
			module: "calendar",
			header: "Family Calendar",
			position: "top_left",
			config: {
				maximumEntries: 12,
				maximumNumberOfDays: 21,
				fetchInterval: 300000,
				fade: false,
				colored: true,
				coloredSymbolOnly: false,
				showLocation: false,
				wrapEvents: true,
				maxTitleLength: 40,
				calendars: [
					{
						name: "primary",
						symbol: "calendar-check",
						color: "#7fb3ff",
						url: "https://calendar.google.com/calendar/ical/fake.person%40example.com/private-0f1e2d3c4b5a69788796a5b4c3d2e1f0/basic.ics"
					},
					{
						name: "group-a",
						symbol: "child",
						color: "#ffb37f",
						url: "https://calendar.google.com/calendar/ical/fakegroupa0001%40group.calendar.google.com/private-aaaabbbbccccddddeeeeffff00001111/basic.ics"
					},
					{
						name: "second-person",
						symbol: "user",
						color: "#b3ff7f",
						url: "https://calendar.google.com/calendar/ical/fake.second%40example.com/private-22223333444455556666777788889999/basic.ics"
					}
				]
			}
		},
		{
			module: "MMM-OpenWeatherMapForecast",
			header: "Weather",
			position: "top_right",
			classes: "default everyone",
			disabled: false,
			config: {
				apikey: "FAKEfakeFAKEfakeFAKEfakeFAKEfakeFAKEfake0123456789",
				latitude: "38.000000",
				longitude: "-77.000000",
				iconset: "4c",
				concise: false,
				forecastLayout: "table",
				showHourlyForecast: true,
				hourlyForecastInterval: 3,
				maxHourliesToShow: 4,
				showDailyForecast: true,
				maxDailiesToShow: 5,
				requestDelay: 2000,
				updateInterval: 10,
				colored: true,
				label_maximum: "max",
				label_high: "H ",
				label_low: "L ",
				label_timeFormat: "h a",
				label_days: ["Sun", "Mon", "Tue", "Wed", "Thur", "Fri", "Sat"],
				label_ordinals: ["N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE", "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW"],
			}
		},
		{
			module: "weather",
			position: "top_right",
			header: "Weather Alerts",
			config: {
				weatherProvider: "openweathermap",
				type: "current",
				location: "Example Town",
				locationID: "0000000",
				apikey: "fake0000000000000000000000000000"
			}
		},
		{
			module: "MMM-GoogleTasks",
			header: "Chores",
			position: "bottom_left",
			config: {
				listID: "FAKElistIDfakeLISTid",
				maxResults: 8,
				showCompleted: false,
				dateFormat: "MMM Do",
				updateInterval: 60000,
				animationSpeed: 2000,
				tableClass: "small",
				credentials: {
					client_id: "000000000000-fakefakefakefakefakefakefakefake.apps.googleusercontent.com",
					client_secret: "FAKE-fakeFAKEfakeFAKEfake00"
				}
			}
		},
		{
			module: "MMM-Sunpower",
			position: "bottom_right",
			header: "Solar",
			config: {
				host: "pvs.example.invalid",
				key: "FAKEsunpowerKEY0000",
				serial: "ZT000000000000000000",
				updateInterval: 300000,
				showDaily: true,
				showLifetime: false,
				units: "kWh"
			}
		},
		{
			module: "MMM-MapTraffic",
			position: "bottom_right",
			config: {
				key: "AIzaFAKEfakeFAKEfakeFAKEfakeFAKEfake00",
				origin: "Home",
				destination: "Office",
				mode: "driving",
				updateInterval: 900000
			}
		},
		{
			module: "compliments",
			position: "lower_third",
			classes: "set0",
			config: {
				updateInterval: 30000, fadeSpeed: 4000, remoteFile: null, classes: "thin large bright",
				compliments: {
					anytime: ["Hey there, you look sharp today", "Hello, you look great today", "Have a good one, see you later"],
					morning: ["Good morning, sunshine and coffee!", "Enjoy your day, it is going to be fine!", "How was your sleep?"],
					afternoon: ["Hello there, afternoon already!", "You look ready for anything!", "Looking good today, keep going!"],
					evening: ["Wow, what a day it has been!", "You look nice, time to rest!", "Hi there, dinner soon?"],
					"....-01-01": ["Happy new year, and many more!"]
				}
			}
		},
		{
			module: "newsfeed",
			position: "bottom_bar",
			classes: "set0",
			config: {
				feeds: [{ title: "Feed 0", url: "https://news.example.invalid/rss/feed0/topstories/headlines.xml" }],
				showSourceTitle: true, showPublishDate: true, broadcastNewsFeeds: true, broadcastNewsUpdates: true,
				reloadInterval: 3600000, updateInterval: 15000, showDescription: false, wrapTitle: true, truncDescription: true
			}
		},
		{
			module: "compliments",
			position: "lower_third",
			classes: "set1",
			config: {
				updateInterval: 30001, fadeSpeed: 4000, remoteFile: null, classes: "thin large bright",
				compliments: {
					anytime: ["Hey there, you look sharp today", "Hello, you look great today", "Have a good one, see you later"],
					morning: ["Good morning, sunshine and coffee!", "Enjoy your day, it is going to be fine!", "How was your sleep?"],
					afternoon: ["Hello there, afternoon already!", "You look ready for anything!", "Looking good today, keep going!"],
					evening: ["Wow, what a day it has been!", "You look nice, time to rest!", "Hi there, dinner soon?"],
					"....-01-01": ["Happy new year, and many more!"]
				}
			}
		},
		{
			module: "newsfeed",
			position: "bottom_bar",
			classes: "set1",
			config: {
				feeds: [{ title: "Feed 1", url: "https://news.example.invalid/rss/feed1/topstories/headlines.xml" }],
				showSourceTitle: true, showPublishDate: true, broadcastNewsFeeds: true, broadcastNewsUpdates: true,
				reloadInterval: 3600001, updateInterval: 15000, showDescription: false, wrapTitle: true, truncDescription: true
			}
		},
		{
			module: "compliments",
			position: "lower_third",
			classes: "set2",
			config: {
				updateInterval: 30002, fadeSpeed: 4000, remoteFile: null, classes: "thin large bright",
				compliments: {
					anytime: ["Hey there, you look sharp today", "Hello, you look great today", "Have a good one, see you later"],
					morning: ["Good morning, sunshine and coffee!", "Enjoy your day, it is going to be fine!", "How was your sleep?"],
					afternoon: ["Hello there, afternoon already!", "You look ready for anything!", "Looking good today, keep going!"],
					evening: ["Wow, what a day it has been!", "You look nice, time to rest!", "Hi there, dinner soon?"],
					"....-01-01": ["Happy new year, and many more!"]
				}
			}
		},
		{
			module: "newsfeed",
			position: "bottom_bar",
			classes: "set2",
			config: {
				feeds: [{ title: "Feed 2", url: "https://news.example.invalid/rss/feed2/topstories/headlines.xml" }],
				showSourceTitle: true, showPublishDate: true, broadcastNewsFeeds: true, broadcastNewsUpdates: true,
				reloadInterval: 3600002, updateInterval: 15000, showDescription: false, wrapTitle: true, truncDescription: true
			}
		},
		{
			module: "compliments",
			position: "lower_third",
			classes: "set3",
			config: {
				updateInterval: 30003, fadeSpeed: 4000, remoteFile: null, classes: "thin large bright",
				compliments: {
					anytime: ["Hey there, you look sharp today", "Hello, you look great today", "Have a good one, see you later"],
					morning: ["Good morning, sunshine and coffee!", "Enjoy your day, it is going to be fine!", "How was your sleep?"],
					afternoon: ["Hello there, afternoon already!", "You look ready for anything!", "Looking good today, keep going!"],
					evening: ["Wow, what a day it has been!", "You look nice, time to rest!", "Hi there, dinner soon?"],
					"....-01-01": ["Happy new year, and many more!"]
				}
			}
		},
		{
			module: "newsfeed",
			position: "bottom_bar",
			classes: "set3",
			config: {
				feeds: [{ title: "Feed 3", url: "https://news.example.invalid/rss/feed3/topstories/headlines.xml" }],
				showSourceTitle: true, showPublishDate: true, broadcastNewsFeeds: true, broadcastNewsUpdates: true,
				reloadInterval: 3600003, updateInterval: 15000, showDescription: false, wrapTitle: true, truncDescription: true
			}
		},
		{
			module: "compliments",
			position: "lower_third",
			classes: "set4",
			config: {
				updateInterval: 30004, fadeSpeed: 4000, remoteFile: null, classes: "thin large bright",
				compliments: {
					anytime: ["Hey there, you look sharp today", "Hello, you look great today", "Have a good one, see you later"],
					morning: ["Good morning, sunshine and coffee!", "Enjoy your day, it is going to be fine!", "How was your sleep?"],
					afternoon: ["Hello there, afternoon already!", "You look ready for anything!", "Looking good today, keep going!"],
					evening: ["Wow, what a day it has been!", "You look nice, time to rest!", "Hi there, dinner soon?"],
					"....-01-01": ["Happy new year, and many more!"]
				}
			}
		},
		{
			module: "newsfeed",
			position: "bottom_bar",
			classes: "set4",
			config: {
				feeds: [{ title: "Feed 4", url: "https://news.example.invalid/rss/feed4/topstories/headlines.xml" }],
				showSourceTitle: true, showPublishDate: true, broadcastNewsFeeds: true, broadcastNewsUpdates: true,
				reloadInterval: 3600004, updateInterval: 15000, showDescription: false, wrapTitle: true, truncDescription: true
			}
		},
		{
			module: "compliments",
			position: "lower_third",
			classes: "set5",
			config: {
				updateInterval: 30005, fadeSpeed: 4000, remoteFile: null, classes: "thin large bright",
				compliments: {
					anytime: ["Hey there, you look sharp today", "Hello, you look great today", "Have a good one, see you later"],
					morning: ["Good morning, sunshine and coffee!", "Enjoy your day, it is going to be fine!", "How was your sleep?"],
					afternoon: ["Hello there, afternoon already!", "You look ready for anything!", "Looking good today, keep going!"],
					evening: ["Wow, what a day it has been!", "You look nice, time to rest!", "Hi there, dinner soon?"],
					"....-01-01": ["Happy new year, and many more!"]
				}
			}
		},
		{
			module: "newsfeed",
			position: "bottom_bar",
			classes: "set5",
			config: {
				feeds: [{ title: "Feed 5", url: "https://news.example.invalid/rss/feed5/topstories/headlines.xml" }],
				showSourceTitle: true, showPublishDate: true, broadcastNewsFeeds: true, broadcastNewsUpdates: true,
				reloadInterval: 3600005, updateInterval: 15000, showDescription: false, wrapTitle: true, truncDescription: true
			}
		},
		{
			module: "compliments",
			position: "lower_third",
			classes: "set6",
			config: {
				updateInterval: 30006, fadeSpeed: 4000, remoteFile: null, classes: "thin large bright",
				compliments: {
					anytime: ["Hey there, you look sharp today", "Hello, you look great today", "Have a good one, see you later"],
					morning: ["Good morning, sunshine and coffee!", "Enjoy your day, it is going to be fine!", "How was your sleep?"],
					afternoon: ["Hello there, afternoon already!", "You look ready for anything!", "Looking good today, keep going!"],
					evening: ["Wow, what a day it has been!", "You look nice, time to rest!", "Hi there, dinner soon?"],
					"....-01-01": ["Happy new year, and many more!"]
				}
			}
		},
		{
			module: "newsfeed",
			position: "bottom_bar",
			classes: "set6",
			config: {
				feeds: [{ title: "Feed 6", url: "https://news.example.invalid/rss/feed6/topstories/headlines.xml" }],
				showSourceTitle: true, showPublishDate: true, broadcastNewsFeeds: true, broadcastNewsUpdates: true,
				reloadInterval: 3600006, updateInterval: 15000, showDescription: false, wrapTitle: true, truncDescription: true
			}
		},
		{
			module: "compliments",
			position: "lower_third",
			classes: "set7",
			config: {
				updateInterval: 30007, fadeSpeed: 4000, remoteFile: null, classes: "thin large bright",
				compliments: {
					anytime: ["Hey there, you look sharp today", "Hello, you look great today", "Have a good one, see you later"],
					morning: ["Good morning, sunshine and coffee!", "Enjoy your day, it is going to be fine!", "How was your sleep?"],
					afternoon: ["Hello there, afternoon already!", "You look ready for anything!", "Looking good today, keep going!"],
					evening: ["Wow, what a day it has been!", "You look nice, time to rest!", "Hi there, dinner soon?"],
					"....-01-01": ["Happy new year, and many more!"]
				}
			}
		},
		{
			module: "newsfeed",
			position: "bottom_bar",
			classes: "set7",
			config: {
				feeds: [{ title: "Feed 7", url: "https://news.example.invalid/rss/feed7/topstories/headlines.xml" }],
				showSourceTitle: true, showPublishDate: true, broadcastNewsFeeds: true, broadcastNewsUpdates: true,
				reloadInterval: 3600007, updateInterval: 15000, showDescription: false, wrapTitle: true, truncDescription: true
			}
		},
		{
			module: "compliments",
			position: "lower_third",
			classes: "set8",
			config: {
				updateInterval: 30008, fadeSpeed: 4000, remoteFile: null, classes: "thin large bright",
				compliments: {
					anytime: ["Hey there, you look sharp today", "Hello, you look great today", "Have a good one, see you later"],
					morning: ["Good morning, sunshine and coffee!", "Enjoy your day, it is going to be fine!", "How was your sleep?"],
					afternoon: ["Hello there, afternoon already!", "You look ready for anything!", "Looking good today, keep going!"],
					evening: ["Wow, what a day it has been!", "You look nice, time to rest!", "Hi there, dinner soon?"],
					"....-01-01": ["Happy new year, and many more!"]
				}
			}
		},
		{
			module: "newsfeed",
			position: "bottom_bar",
			classes: "set8",
			config: {
				feeds: [{ title: "Feed 8", url: "https://news.example.invalid/rss/feed8/topstories/headlines.xml" }],
				showSourceTitle: true, showPublishDate: true, broadcastNewsFeeds: true, broadcastNewsUpdates: true,
				reloadInterval: 3600008, updateInterval: 15000, showDescription: false, wrapTitle: true, truncDescription: true
			}
		},
		{
			module: "compliments",
			position: "lower_third",
			classes: "set9",
			config: {
				updateInterval: 30009, fadeSpeed: 4000, remoteFile: null, classes: "thin large bright",
				compliments: {
					anytime: ["Hey there, you look sharp today", "Hello, you look great today", "Have a good one, see you later"],
					morning: ["Good morning, sunshine and coffee!", "Enjoy your day, it is going to be fine!", "How was your sleep?"],
					afternoon: ["Hello there, afternoon already!", "You look ready for anything!", "Looking good today, keep going!"],
					evening: ["Wow, what a day it has been!", "You look nice, time to rest!", "Hi there, dinner soon?"],
					"....-01-01": ["Happy new year, and many more!"]
				}
			}
		},
		{
			module: "newsfeed",
			position: "bottom_bar",
			classes: "set9",
			config: {
				feeds: [{ title: "Feed 9", url: "https://news.example.invalid/rss/feed9/topstories/headlines.xml" }],
				showSourceTitle: true, showPublishDate: true, broadcastNewsFeeds: true, broadcastNewsUpdates: true,
				reloadInterval: 3600009, updateInterval: 15000, showDescription: false, wrapTitle: true, truncDescription: true
			}
		},
		{
			module: "compliments",
			position: "lower_third",
			classes: "set10",
			config: {
				updateInterval: 30010, fadeSpeed: 4000, remoteFile: null, classes: "thin large bright",
				compliments: {
					anytime: ["Hey there, you look sharp today", "Hello, you look great today", "Have a good one, see you later"],
					morning: ["Good morning, sunshine and coffee!", "Enjoy your day, it is going to be fine!", "How was your sleep?"],
					afternoon: ["Hello there, afternoon already!", "You look ready for anything!", "Looking good today, keep going!"],
					evening: ["Wow, what a day it has been!", "You look nice, time to rest!", "Hi there, dinner soon?"],
					"....-01-01": ["Happy new year, and many more!"]
				}
			}
		},
		{
			module: "newsfeed",
			position: "bottom_bar",
			classes: "set10",
			config: {
				feeds: [{ title: "Feed 10", url: "https://news.example.invalid/rss/feed10/topstories/headlines.xml" }],
				showSourceTitle: true, showPublishDate: true, broadcastNewsFeeds: true, broadcastNewsUpdates: true,
				reloadInterval: 3600010, updateInterval: 15000, showDescription: false, wrapTitle: true, truncDescription: true
			}
		},
		{
			module: "MMM-ModuleScheduler",
			config: {
				global_schedule: { from: "0 6 * * *", to: "0 23 * * *" },
				notification_schedule: [
					{ notification: "REMOTE_ACTION", schedule: "0 23 * * *", payload: { action: "MONITOROFF" } },
					{ notification: "REMOTE_ACTION", schedule: "0 6 * * *", payload: { action: "MONITORON" } }
				]
			}
		},
	]
};

/*************** DO NOT EDIT THE LINE BELOW ***************/
if (typeof module !== "undefined") { module.exports = config; }
